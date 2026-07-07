"""
MCP Client — used by agents to discover and call tools on the MCP Server.

Each agent gets its own MCP client instance. The client:
  1. Connects to the MCP server (in-process or HTTP)
  2. Discovers available tools via tools/list
  3. Calls tools via tools/call
  4. Handles reconnection, retry, timeout, and health-check

Supports two transport modes:
  - DIRECT: Direct Python object call (fastest, used in-process)
  - HTTP:   HTTP POST to the MCP/SSE endpoint (used for remote)
"""

import json
import asyncio
import time
import logging
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field

from config import resilience

logger = logging.getLogger("mcp-client")


@dataclass
class MCPToolDef:
    """Tool definition discovered from MCP server."""
    name: str
    description: str
    inputSchema: Dict[str, Any]


@dataclass
class MCPCallResult:
    """Result from an MCP tool call."""
    success: bool
    content: str
    tool_name: str
    error: Optional[str] = None
    retry_attempt: int = 0


class MCPConnectionError(Exception):
    """Raised when the MCP server is unreachable after retries."""


class MCPTimeoutError(Exception):
    """Raised when an MCP call exceeds its timeout."""


class MCPToolError(Exception):
    """Raised when a tool execution fails (non-retryable)."""


# ============================================================
# Retry & Backoff helpers
# ============================================================

def _backoff_delay(attempt: int) -> float:
    """Exponential backoff with jitter."""
    import random
    d = min(
        resilience.mcp_retry_base_delay * (2 ** attempt),
        resilience.mcp_retry_max_delay,
    )
    return d * (0.5 + random.random())


def _is_retryable_error(exc: Exception) -> bool:
    """Determine whether an exception is transient (worth retrying)."""
    name = type(exc).__name__
    msg = str(exc).lower()
    retryable_names = {
        "TimeoutError", "ConnectionError", "ConnectionRefusedError",
        "ConnectionResetError", "BrokenPipeError", "MCPTimeoutError",
        "MCPConnectionError",
    }
    if name in retryable_names:
        return True
    retryable_keywords = [
        "timeout", "timed out", "connection", "refused", "reset",
        "broken pipe", "temporary", "unavailable", "try again",
    ]
    return any(kw in msg for kw in retryable_keywords)


# ============================================================
# Health Check helper
# ============================================================

def _now() -> float:
    return time.monotonic()


# ============================================================
# Base class
# ============================================================

class BaseMCPClient:
    """Abstract MCP client interface."""

    async def initialize(self) -> bool:
        raise NotImplementedError

    async def list_tools(self) -> List[MCPToolDef]:
        raise NotImplementedError

    async def call_tool(self, name: str, arguments: Dict[str, Any]) -> MCPCallResult:
        raise NotImplementedError

    @property
    def is_connected(self) -> bool:
        raise NotImplementedError

    async def health_check(self) -> bool:
        """Verify the connection is actually alive."""
        raise NotImplementedError

    async def ensure_connected(self) -> bool:
        """Ensure we have an active connection; reconnect if needed."""
        if not self.is_connected or not await self.health_check():
            return await self.initialize()
        return True


# ============================================================
# Direct (in-process) MCP Client — with retry + timeout + health
# ============================================================

class DirectMCPClient(BaseMCPClient):
    """
    Direct in-process MCP client — calls the MCPServer object directly.
    No network overhead. Used when MCP Server runs in the same Python process.
    """

    def __init__(self):
        self._server = None
        self._tools: Dict[str, MCPToolDef] = {}
        self._connected = False
        self._request_id = 0
        self._last_health_check: float = 0.0

    async def initialize(self) -> bool:
        """Get server reference and discover tools, with retry."""
        from mcp_server import get_mcp_server

        last_error = None
        for attempt in range(resilience.mcp_retry_max + 1):
            try:
                self._server = get_mcp_server()

                # Discover tools with timeout
                response = await asyncio.wait_for(
                    self._server.handle_message_dict({
                        "jsonrpc": "2.0",
                        "id": self._next_id(),
                        "method": "tools/list",
                        "params": {},
                    }),
                    timeout=resilience.mcp_call_timeout,
                )

                tools_data = response.get("result", {}).get("tools", [])
                self._tools.clear()
                for t in tools_data:
                    self._tools[t["name"]] = MCPToolDef(
                        name=t["name"],
                        description=t.get("description", ""),
                        inputSchema=t.get("inputSchema", {}),
                    )

                self._connected = True
                self._last_health_check = _now()
                logger.info(
                    "[MCP Client] Initialized, discovered %d tools", len(self._tools)
                )
                return True

            except asyncio.TimeoutError:
                last_error = MCPTimeoutError(
                    f"MCP tools/list timed out after {resilience.mcp_call_timeout}s"
                )
            except Exception as e:
                last_error = e

            if attempt < resilience.mcp_retry_max and _is_retryable_error(last_error):
                delay = _backoff_delay(attempt)
                logger.warning(
                    "[MCP Client] Init attempt %d/%d failed: %s. Retrying in %.1fs...",
                    attempt + 1, resilience.mcp_retry_max, last_error, delay,
                )
                await asyncio.sleep(delay)
            else:
                break

        logger.error(
            "[MCP Client] Init failed after %d attempts: %s",
            resilience.mcp_retry_max + 1, last_error,
        )
        return False

    async def list_tools(self) -> List[MCPToolDef]:
        if not self._connected:
            await self.ensure_connected()
        return list(self._tools.values())

    async def call_tool(
        self, name: str, arguments: Dict[str, Any]
    ) -> MCPCallResult:
        """Call a tool with retry and timeout."""
        if not self._connected:
            await self.ensure_connected()

        last_result = None
        for attempt in range(resilience.mcp_retry_max + 1):
            try:
                response = await asyncio.wait_for(
                    self._server.handle_message_dict({
                        "jsonrpc": "2.0",
                        "id": self._next_id(),
                        "method": "tools/call",
                        "params": {"name": name, "arguments": arguments},
                    }),
                    timeout=resilience.mcp_call_timeout,
                )

                result = response.get("result", {})
                content_blocks = result.get("content", [])
                is_error = result.get("isError", False)

                # Extract text from content blocks
                text = ""
                for block in content_blocks:
                    if block.get("type") == "text":
                        text += block.get("text", "")

                call_result = MCPCallResult(
                    success=not is_error,
                    content=text,
                    tool_name=name,
                    error=text if is_error else None,
                    retry_attempt=attempt,
                )

                # Don't retry tool-level errors (the tool itself failed; retrying won't help)
                if is_error:
                    return call_result

                return call_result

            except asyncio.TimeoutError:
                last_result = MCPCallResult(
                    success=False, content="", tool_name=name,
                    error=f"工具调用超时 ({resilience.mcp_call_timeout}s)",
                    retry_attempt=attempt,
                )
            except Exception as e:
                last_result = MCPCallResult(
                    success=False, content="", tool_name=name,
                    error=str(e), retry_attempt=attempt,
                )

            if attempt < resilience.mcp_retry_max and _is_retryable_error(e if 'e' in dir() else Exception(str(last_result.error))):
                delay = _backoff_delay(attempt)
                logger.warning(
                    "[MCP Client] call_tool '%s' attempt %d/%d failed: %s. Retrying in %.1fs...",
                    name, attempt + 1, resilience.mcp_retry_max,
                    last_result.error, delay,
                )
                await asyncio.sleep(delay)
            else:
                break

        if last_result:
            last_result.retry_attempt = resilience.mcp_retry_max
        return last_result or MCPCallResult(
            success=False, content="", tool_name=name, error="unknown error",
        )

    async def health_check(self) -> bool:
        """Ping the server to verify connectivity."""
        if not self._server or not self._connected:
            return False

        # Throttle health checks
        now = _now()
        if now - self._last_health_check < resilience.mcp_health_check_interval:
            return True  # Assume alive if recently checked

        try:
            response = await asyncio.wait_for(
                self._server.handle_message_dict({
                    "jsonrpc": "2.0",
                    "id": self._next_id(),
                    "method": "ping",
                    "params": {},
                }),
                timeout=resilience.mcp_connect_timeout,
            )
            alive = response.get("result", {}).get("pong", False) is True
            if alive:
                self._last_health_check = now
            else:
                self._connected = False
            return alive
        except Exception:
            self._connected = False
            return False

    @property
    def is_connected(self) -> bool:
        return self._connected

    def _next_id(self) -> int:
        self._request_id += 1
        return self._request_id

    def get_tool(self, name: str) -> Optional[MCPToolDef]:
        """Get a specific tool definition."""
        return self._tools.get(name)

    def get_tool_names(self) -> List[str]:
        return list(self._tools.keys())

    def invalidate_tool_cache(self):
        """Force re-discovery of tools on next list_tools call."""
        self._tools.clear()
        self._connected = False


# ============================================================
# HTTP MCP Client — with retry + timeout + health check
# ============================================================

class HTTPMCPClient(BaseMCPClient):
    """
    HTTP-based MCP client — connects to MCP server over HTTP.
    Used when MCP Server runs in a separate process or remote host.
    """

    def __init__(self, base_url: str = "http://localhost:8777"):
        self.base_url = base_url.rstrip("/")
        self._tools: Dict[str, MCPToolDef] = {}
        self._connected = False
        self._request_id = 0
        self._session = None
        self._last_health_check: float = 0.0

    async def _ensure_session(self):
        if self._session is None:
            import aiohttp
            timeout = aiohttp.ClientTimeout(
                total=resilience.mcp_call_timeout,
                connect=resilience.mcp_connect_timeout,
                sock_read=resilience.mcp_call_timeout,
            )
            connector = aiohttp.TCPConnector(
                limit=resilience.http_pool_max_connections,
                limit_per_host=resilience.http_pool_max_connections,
                keepalive_timeout=resilience.http_keepalive_timeout,
                enable_cleanup_closed=True,
                force_close=False,
            )
            self._session = aiohttp.ClientSession(
                timeout=timeout,
                connector=connector,
            )

    async def _post_json(self, data: Dict[str, Any]) -> Dict[str, Any]:
        await self._ensure_session()
        async with self._session.post(
            f"{self.base_url}/mcp/message",
            json=data,
        ) as resp:
            resp.raise_for_status()
            return await resp.json()

    async def initialize(self) -> bool:
        await self._ensure_session()

        last_error = None
        for attempt in range(resilience.mcp_retry_max + 1):
            try:
                # Initialize handshake
                init_response = await asyncio.wait_for(
                    self._post_json({
                        "jsonrpc": "2.0",
                        "id": self._next_id(),
                        "method": "initialize",
                        "params": {
                            "clientInfo": {
                                "name": "ai-ee-copilot-agent",
                                "version": "1.0.0",
                            },
                        },
                    }),
                    timeout=resilience.mcp_connect_timeout,
                )

                if "error" in init_response:
                    err_msg = init_response["error"].get("message", "Unknown")
                    logger.error("[MCP Client] Initialize rejected: %s", err_msg)
                    return False

                # Discover tools
                tools_response = await asyncio.wait_for(
                    self._post_json({
                        "jsonrpc": "2.0",
                        "id": self._next_id(),
                        "method": "tools/list",
                        "params": {},
                    }),
                    timeout=resilience.mcp_call_timeout,
                )

                tools_data = tools_response.get("result", {}).get("tools", [])
                self._tools.clear()
                for t in tools_data:
                    self._tools[t["name"]] = MCPToolDef(
                        name=t["name"],
                        description=t.get("description", ""),
                        inputSchema=t.get("inputSchema", {}),
                    )

                self._connected = True
                self._last_health_check = _now()
                logger.info(
                    "[MCP Client] HTTP client initialized, %d tools", len(self._tools)
                )
                return True

            except asyncio.TimeoutError:
                last_error = MCPTimeoutError(
                    f"HTTP MCP init timed out after {resilience.mcp_connect_timeout}s"
                )
            except Exception as e:
                last_error = e

            if attempt < resilience.mcp_retry_max and _is_retryable_error(last_error):
                delay = _backoff_delay(attempt)
                logger.warning(
                    "[MCP Client] HTTP init attempt %d/%d failed: %s. Retrying in %.1fs...",
                    attempt + 1, resilience.mcp_retry_max, last_error, delay,
                )
                await asyncio.sleep(delay)
            else:
                break

        logger.error(
            "[MCP Client] HTTP init failed after %d attempts: %s",
            resilience.mcp_retry_max + 1, last_error,
        )
        return False

    async def list_tools(self) -> List[MCPToolDef]:
        if not self._connected:
            await self.ensure_connected()
        return list(self._tools.values())

    async def call_tool(
        self, name: str, arguments: Dict[str, Any]
    ) -> MCPCallResult:
        """Call a tool over HTTP with retry and timeout."""
        if not self._connected:
            await self.ensure_connected()

        last_result = None
        for attempt in range(resilience.mcp_retry_max + 1):
            try:
                response = await asyncio.wait_for(
                    self._post_json({
                        "jsonrpc": "2.0",
                        "id": self._next_id(),
                        "method": "tools/call",
                        "params": {"name": name, "arguments": arguments},
                    }),
                    timeout=resilience.mcp_call_timeout,
                )

                if "error" in response:
                    err_msg = response["error"].get("message", "Unknown error")
                    return MCPCallResult(
                        success=False, content="", tool_name=name,
                        error=err_msg, retry_attempt=attempt,
                    )

                result = response.get("result", {})
                content_blocks = result.get("content", [])
                is_error = result.get("isError", False)

                text = ""
                for block in content_blocks:
                    if block.get("type") == "text":
                        text += block.get("text", "")

                call_result = MCPCallResult(
                    success=not is_error,
                    content=text,
                    tool_name=name,
                    error=text if is_error else None,
                    retry_attempt=attempt,
                )

                if is_error:
                    return call_result
                return call_result

            except asyncio.TimeoutError:
                last_result = MCPCallResult(
                    success=False, content="", tool_name=name,
                    error=f"HTTP工具调用超时 ({resilience.mcp_call_timeout}s)",
                    retry_attempt=attempt,
                )
            except Exception as e:
                last_result = MCPCallResult(
                    success=False, content="", tool_name=name,
                    error=str(e), retry_attempt=attempt,
                )

            if attempt < resilience.mcp_retry_max and _is_retryable_error(
                e if 'e' in dir() else Exception(str(last_result.error))
            ):
                delay = _backoff_delay(attempt)
                logger.warning(
                    "[MCP Client] HTTP call_tool '%s' attempt %d/%d failed: %s. Retrying in %.1fs...",
                    name, attempt + 1, resilience.mcp_retry_max,
                    last_result.error, delay,
                )
                await asyncio.sleep(delay)
            else:
                break

        if last_result:
            last_result.retry_attempt = resilience.mcp_retry_max
        return last_result or MCPCallResult(
            success=False, content="", tool_name=name, error="unknown error",
        )

    async def health_check(self) -> bool:
        """Ping the MCP server to verify HTTP connectivity."""
        if not self._connected:
            return False

        now = _now()
        if now - self._last_health_check < resilience.mcp_health_check_interval:
            return True

        try:
            await self._ensure_session()
            response = await asyncio.wait_for(
                self._post_json({
                    "jsonrpc": "2.0",
                    "id": self._next_id(),
                    "method": "ping",
                    "params": {},
                }),
                timeout=resilience.mcp_connect_timeout,
            )
            alive = response.get("result", {}).get("pong", False) is True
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
            return await self.initialize()
        return True

    @property
    def is_connected(self) -> bool:
        return self._connected

    def _next_id(self) -> int:
        self._request_id += 1
        return self._request_id

    def invalidate_tool_cache(self):
        """Force re-discovery of tools on next list_tools call."""
        self._tools.clear()
        self._connected = False

    async def close(self):
        if self._session:
            await self._session.close()
            self._session = None
            self._connected = False


# ============================================================
# Factory
# ============================================================

def create_mcp_client(mode: str = "direct") -> BaseMCPClient:
    """
    Factory: create the appropriate MCP client.

    Args:
        mode: "direct" (in-process, fastest) or "http" (via HTTP)
    """
    if mode == "direct":
        return DirectMCPClient()
    elif mode == "http":
        return HTTPMCPClient()
    else:
        raise ValueError(f"Unknown MCP client mode: {mode}")
