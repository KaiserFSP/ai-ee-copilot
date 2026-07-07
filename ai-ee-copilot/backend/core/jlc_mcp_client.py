"""
JLC MCP Client — bridges the Python backend to the jlcmcp (嘉立创 EDA) Node.js MCP server.

Architecture:
  Python Agent → JLCMCPClient (stdio subprocess) → jlcmcp Node.js MCP server
      → WebSocket → gateway → jlc-bridge plugin → 嘉立创 EDA

The client spawns the jlcmcp Node.js process and communicates via JSON-RPC 2.0
over stdin/stdout. It handles:
  - Process lifecycle (start, health check, restart, shutdown)
  - JSON-RPC protocol (initialize, tools/list, tools/call)
  - Timeout, retry, and reconnection
  - Graceful degradation when jlcmcp is not available
"""

import json
import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field

from config import resilience

logger = logging.getLogger("jlc-mcp-client")

# ============================================================
# Path resolution — find jlcmcp in the project
# ============================================================

def _find_jlcmcp_root() -> Optional[Path]:
    """Find the jlcmcp project root directory."""
    # Strategy 1: check sibling to ai-ee-copilot (monorepo layout)
    candidates = [
        Path(__file__).resolve().parent.parent.parent.parent / "jlcmcp",  # f:/lmuiwlbk/jlcmcp
        Path(__file__).resolve().parent.parent.parent / "jlcmcp",
        Path(os.getcwd()) / "jlcmcp",
    ]
    for p in candidates:
        dist_js = p / "dist" / "index.js"
        if dist_js.exists():
            return p
    return None


JLCMCP_ROOT = _find_jlcmcp_root()
JLCMCP_ENTRY = str(JLCMCP_ROOT / "dist" / "index.js") if JLCMCP_ROOT else "jlcmcp/dist/index.js"


# ============================================================
# Data types
# ============================================================

@dataclass
class JLCToolDef:
    """A JLC MCP tool definition."""
    name: str
    description: str
    inputSchema: Dict[str, Any]


@dataclass
class JLCCallResult:
    """Result from a JLC MCP tool call."""
    success: bool
    content: str
    tool_name: str
    error: Optional[str] = None
    is_image: bool = False
    image_data: Optional[str] = None
    image_mime: Optional[str] = None


# ============================================================
# JLC MCP Client — stdio subprocess bridge
# ============================================================

class JLCMCPClient:
    """
    Manages a stdio subprocess connection to the jlcmcp Node.js MCP server.

    Usage:
        client = JLCMCPClient()
        await client.initialize()
        tools = await client.list_tools()
        result = await client.call_tool("pcb_get_state", {})
        await client.shutdown()
    """

    # Tool categories for filtering
    TOOL_CATEGORIES = {
        "state": [  # 状态查询
            "pcb_get_state", "pcb_screenshot", "pcb_run_drc",
            "pcb_get_tracks", "pcb_get_pads", "pcb_get_net_primitives",
            "pcb_get_board_info", "pcb_get_feature_support", "pcb_ping",
        ],
        "component": [  # 元件操作
            "pcb_move_component", "pcb_relocate_component", "pcb_batch_move",
            "pcb_select_component", "pcb_delete_selected", "pcb_create_component",
        ],
        "routing": [  # 走线/过孔
            "pcb_route_track", "pcb_create_via",
            "pcb_delete_tracks", "pcb_delete_via",
        ],
        "copper": [  # 铺铜/禁布区
            "pcb_create_copper_pour", "pcb_delete_pour",
            "pcb_create_keepout", "pcb_delete_keepout",
        ],
        "silkscreen": [  # 丝印
            "pcb_get_silkscreens", "pcb_move_silkscreen", "pcb_auto_silkscreen",
        ],
        "advanced": [  # 高级约束
            "pcb_create_diff_pair", "pcb_list_diff_pairs", "pcb_delete_diff_pair",
            "pcb_create_equal_length", "pcb_list_equal_lengths", "pcb_delete_equal_length",
        ],
        "schematic": [  # 原理图/文档
            "sch_get_state", "sch_get_netlist", "sch_run_drc", "pcb_open_document",
        ],
        "calculator": [  # 计算工具
            "calc_impedance", "calc_trace_width",
        ],
        "agent": [  # PCB Agent
            "pcb_agent",
        ],
    }

    # Read-only tools (safe for analysis without modifying the design)
    READONLY_TOOLS = [
        "pcb_get_state", "pcb_screenshot", "pcb_run_drc",
        "pcb_get_tracks", "pcb_get_pads", "pcb_get_net_primitives",
        "pcb_get_board_info", "pcb_get_feature_support", "pcb_ping",
        "pcb_get_silkscreens", "pcb_list_diff_pairs", "pcb_list_equal_lengths",
        "sch_get_state", "sch_get_netlist", "sch_run_drc",
        "calc_impedance", "calc_trace_width",
    ]

    # Write tools (modify the PCB/schematic — require user confirmation)
    WRITE_TOOLS = [
        "pcb_move_component", "pcb_relocate_component", "pcb_batch_move",
        "pcb_select_component", "pcb_delete_selected", "pcb_create_component",
        "pcb_route_track", "pcb_create_via", "pcb_delete_tracks", "pcb_delete_via",
        "pcb_create_copper_pour", "pcb_delete_pour",
        "pcb_create_keepout", "pcb_delete_keepout",
        "pcb_move_silkscreen", "pcb_auto_silkscreen",
        "pcb_create_diff_pair", "pcb_delete_diff_pair",
        "pcb_create_equal_length", "pcb_delete_equal_length",
        "pcb_open_document",
        "pcb_agent",
    ]

    def __init__(
        self,
        node_path: str = "node",
        gateway_url: Optional[str] = None,
        anthropic_api_key: Optional[str] = None,
        agent_model: Optional[str] = None,
    ):
        self._node_path = node_path
        self._gateway_url = gateway_url or os.environ.get(
            "GATEWAY_WS_URL", "ws://127.0.0.1:18800/ws/bridge"
        )
        self._anthropic_api_key = anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        self._agent_model = agent_model or os.environ.get(
            "AGENT_MODEL", "claude-sonnet-4-20250514"
        )

        self._process: Optional[asyncio.subprocess.Process] = None
        self._tools: Dict[str, JLCToolDef] = {}
        self._connected: bool = False
        self._request_id: int = 0
        self._lock = asyncio.Lock()
        self._last_health_check: float = 0.0

        # Buffers for stdio line reading
        self._stdout_buffer: bytes = b""
        self._stderr_buffer: bytes = b""

    @property
    def is_connected(self) -> bool:
        return self._connected and self._process is not None

    @property
    def tool_count(self) -> int:
        return len(self._tools)

    def get_tool_names(self) -> List[str]:
        return list(self._tools.keys())

    def get_tool(self, name: str) -> Optional[JLCToolDef]:
        return self._tools.get(name)

    def get_readonly_tool_names(self) -> List[str]:
        """Return names of read-only tools currently available."""
        return [n for n in self.READONLY_TOOLS if n in self._tools]

    def get_write_tool_names(self) -> List[str]:
        """Return names of write tools currently available."""
        return [n for n in self.WRITE_TOOLS if n in self._tools]

    # ---- Lifecycle ----

    async def initialize(self) -> bool:
        """
        Start the jlcmcp Node.js process and perform MCP handshake.
        Returns True on success, False on failure.
        """
        async with self._lock:
            if self._connected:
                return True

            logger.info("[JLC MCP] Starting jlcmcp process...")

            try:
                # Build environment
                env = os.environ.copy()
                env["GATEWAY_WS_URL"] = self._gateway_url
                if self._anthropic_api_key:
                    env["ANTHROPIC_API_KEY"] = self._anthropic_api_key
                if self._agent_model:
                    env["AGENT_MODEL"] = self._agent_model

                # Resolve entry point
                entry = JLCMCP_ENTRY
                if not Path(entry).exists():
                    # Try to find it relative to the project
                    alt = Path(__file__).resolve().parent.parent.parent.parent / "jlcmcp" / "dist" / "index.js"
                    if alt.exists():
                        entry = str(alt)

                logger.info(f"[JLC MCP] Entry: {entry}")
                logger.info(f"[JLC MCP] Gateway URL: {self._gateway_url}")

                # Spawn the Node.js process
                self._process = await asyncio.create_subprocess_exec(
                    self._node_path, entry,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    env=env,
                )

                # MCP initialize handshake
                init_response = await self._send_request("initialize", {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {
                        "name": "ai-ee-copilot",
                        "version": "1.0.0",
                    },
                })

                if init_response is None:
                    logger.error("[JLC MCP] No response to initialize")
                    await self._kill_process()
                    return False

                if "error" in init_response:
                    err = init_response["error"].get("message", "Unknown")
                    logger.error(f"[JLC MCP] Initialize rejected: {err}")
                    await self._kill_process()
                    return False

                server_info = init_response.get("result", {}).get("serverInfo", {})
                logger.info(
                    f"[JLC MCP] Connected: {server_info.get('name', 'unknown')} "
                    f"v{server_info.get('version', '?')}"
                )

                # Send initialized notification
                await self._send_notification("notifications/initialized", {})

                # Discover tools
                tools_response = await self._send_request("tools/list", {})
                if tools_response is None:
                    logger.error("[JLC MCP] No response to tools/list")
                    await self._kill_process()
                    return False

                tools_data = tools_response.get("result", {}).get("tools", [])
                self._tools.clear()
                for t in tools_data:
                    self._tools[t["name"]] = JLCToolDef(
                        name=t["name"],
                        description=t.get("description", ""),
                        inputSchema=t.get("inputSchema", {}),
                    )

                self._connected = True
                self._last_health_check = time.monotonic()
                logger.info(
                    f"[JLC MCP] Initialized successfully with {len(self._tools)} tools"
                )
                return True

            except FileNotFoundError:
                logger.error(
                    f"[JLC MCP] Node.js not found or jlcmcp entry missing: {JLCMCP_ENTRY}. "
                    f"Please run: cd jlcmcp && npm install && npm run build"
                )
                return False
            except Exception as e:
                logger.exception(f"[JLC MCP] Init failed: {e}")
                await self._kill_process()
                return False

    async def shutdown(self):
        """Gracefully shut down the jlcmcp process."""
        async with self._lock:
            await self._kill_process()
            self._connected = False
            self._tools.clear()

    async def _kill_process(self):
        """Terminate the subprocess if running."""
        if self._process:
            try:
                self._process.stdin.close()
            except Exception:
                pass
            try:
                self._process.kill()
            except Exception:
                pass
            try:
                await asyncio.wait_for(self._process.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                pass
            self._process = None

    # ---- Tool Discovery ----

    async def list_tools(self, category: Optional[str] = None) -> List[JLCToolDef]:
        """
        List all available JLC MCP tools, optionally filtered by category.

        Categories: state, component, routing, copper, silkscreen,
                    advanced, schematic, calculator, agent
        """
        if not self._connected:
            await self.ensure_connected()

        tools = list(self._tools.values())

        if category and category in self.TOOL_CATEGORIES:
            allowed = set(self.TOOL_CATEGORIES[category])
            tools = [t for t in tools if t.name in allowed]

        return tools

    async def list_readonly_tools(self) -> List[JLCToolDef]:
        """List read-only tools (safe for analysis)."""
        if not self._connected:
            await self.ensure_connected()
        return [t for t in self._tools.values() if t.name in self.READONLY_TOOLS]

    async def list_write_tools(self) -> List[JLCToolDef]:
        """List write tools (modify PCB/schematic)."""
        if not self._connected:
            await self.ensure_connected()
        return [t for t in self._tools.values() if t.name in self.WRITE_TOOLS]

    # ---- Tool Execution ----

    async def call_tool(
        self,
        name: str,
        arguments: Dict[str, Any] = None,
        timeout: float = None,
    ) -> JLCCallResult:
        """
        Call a JLC MCP tool with retry and timeout.

        Args:
            name: Tool name (e.g. "pcb_get_state")
            arguments: Tool arguments dict
            timeout: Override default timeout (seconds)

        Returns:
            JLCCallResult with success/content/error
        """
        if not self._connected:
            await self.ensure_connected()

        if arguments is None:
            arguments = {}

        timeout = timeout or resilience.mcp_call_timeout

        last_error = None
        for attempt in range(resilience.mcp_retry_max + 1):
            try:
                response = await asyncio.wait_for(
                    self._send_request("tools/call", {
                        "name": name,
                        "arguments": arguments,
                    }),
                    timeout=timeout,
                )

                if response is None:
                    return JLCCallResult(
                        success=False, content="", tool_name=name,
                        error="No response from jlcmcp server",
                    )

                if "error" in response:
                    err_msg = response["error"].get("message", "Unknown error")
                    return JLCCallResult(
                        success=False, content="", tool_name=name,
                        error=err_msg,
                    )

                result = response.get("result", {})
                content_blocks = result.get("content", [])
                is_error = result.get("isError", False)

                # Extract text and images from content blocks
                text_parts = []
                image_data = None
                image_mime = None

                for block in content_blocks:
                    if block.get("type") == "text":
                        text_parts.append(block.get("text", ""))
                    elif block.get("type") == "image":
                        image_data = block.get("data", "")
                        image_mime = block.get("mimeType", "image/png")

                text = "\n".join(text_parts)

                return JLCCallResult(
                    success=not is_error,
                    content=text,
                    tool_name=name,
                    error=text if is_error else None,
                    is_image=bool(image_data),
                    image_data=image_data,
                    image_mime=image_mime,
                )

            except asyncio.TimeoutError:
                last_error = f"Tool call timed out after {timeout}s"
            except Exception as e:
                last_error = str(e)

            if attempt < resilience.mcp_retry_max:
                delay = min(
                    resilience.mcp_retry_base_delay * (2 ** attempt),
                    resilience.mcp_retry_max_delay,
                )
                logger.warning(
                    f"[JLC MCP] call_tool '{name}' attempt {attempt + 1}/{resilience.mcp_retry_max} "
                    f"failed: {last_error}. Retrying in {delay:.1f}s..."
                )
                await asyncio.sleep(delay)

        return JLCCallResult(
            success=False, content="", tool_name=name,
            error=last_error or "Unknown error",
        )

    # ---- Health Check ----

    async def health_check(self) -> bool:
        """Ping the jlcmcp server to verify connectivity."""
        if not self._process or not self._connected:
            return False

        now = time.monotonic()
        if now - self._last_health_check < resilience.mcp_health_check_interval:
            return True

        try:
            response = await asyncio.wait_for(
                self._send_request("ping", {}),
                timeout=5.0,
            )
            alive = response is not None and "error" not in response
            if alive:
                self._last_health_check = now
            else:
                self._connected = False
            return alive
        except Exception:
            self._connected = False
            return False

    async def ensure_connected(self) -> bool:
        """Ensure we have an active connection; reconnect if needed."""
        if not self._connected or not await self.health_check():
            logger.info("[JLC MCP] Reconnecting...")
            await self._kill_process()
            return await self.initialize()
        return True

    # ---- JSON-RPC stdio communication ----

    async def _send_request(
        self, method: str, params: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """Send a JSON-RPC request and wait for the response."""
        if not self._process or self._process.stdin is None:
            return None

        self._request_id += 1
        request = {
            "jsonrpc": "2.0",
            "id": self._request_id,
            "method": method,
            "params": params,
        }

        try:
            payload = json.dumps(request, ensure_ascii=False) + "\n"
            self._process.stdin.write(payload.encode("utf-8"))
            await self._process.stdin.drain()
        except Exception as e:
            logger.error(f"[JLC MCP] Failed to write to stdin: {e}")
            self._connected = False
            return None

        # Read response from stdout
        try:
            response_line = await asyncio.wait_for(
                self._read_line(), timeout=resilience.mcp_call_timeout
            )
            if response_line:
                return json.loads(response_line)
            return None
        except asyncio.TimeoutError:
            logger.error(f"[JLC MCP] Timeout waiting for response to {method}")
            return None
        except json.JSONDecodeError as e:
            logger.error(f"[JLC MCP] Invalid JSON response: {e}")
            return None
        except Exception as e:
            logger.error(f"[JLC MCP] Read error: {e}")
            self._connected = False
            return None

    async def _send_notification(self, method: str, params: Dict[str, Any]):
        """Send a JSON-RPC notification (no response expected)."""
        if not self._process or self._process.stdin is None:
            return

        notification = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
        }

        try:
            payload = json.dumps(notification, ensure_ascii=False) + "\n"
            self._process.stdin.write(payload.encode("utf-8"))
            await self._process.stdin.drain()
        except Exception as e:
            logger.error(f"[JLC MCP] Failed to send notification: {e}")

    async def _read_line(self) -> Optional[str]:
        """Read one line from the subprocess stdout."""
        if not self._process or self._process.stdout is None:
            return None

        while True:
            # Check if we have a complete line in the buffer
            if b"\n" in self._stdout_buffer:
                line, self._stdout_buffer = self._stdout_buffer.split(b"\n", 1)
                return line.decode("utf-8").strip()

            # Read more data
            try:
                chunk = await self._process.stdout.read(4096)
                if not chunk:
                    # Process closed stdout
                    self._connected = False
                    return None
                self._stdout_buffer += chunk
            except Exception as e:
                logger.error(f"[JLC MCP] stdout read error: {e}")
                return None


# ============================================================
# Global instance
# ============================================================

_jlc_client: Optional[JLCMCPClient] = None


def get_jlc_client() -> JLCMCPClient:
    """Get or create the global JLC MCP client instance."""
    global _jlc_client
    if _jlc_client is None:
        _jlc_client = JLCMCPClient()
    return _jlc_client


async def init_jlc_client() -> bool:
    """Initialize the JLC MCP client. Returns True if successful."""
    client = get_jlc_client()
    if client.is_connected:
        return True
    return await client.initialize()


async def shutdown_jlc_client():
    """Shutdown the JLC MCP client."""
    global _jlc_client
    if _jlc_client:
        await _jlc_client.shutdown()
        _jlc_client = None
