"""
MCP (Model Context Protocol) Server — exposes all engineering tools via JSON-RPC 2.0.

Protocol: https://spec.modelcontextprotocol.io/
Transport: SSE (Server-Sent Events) over HTTP for integration with FastAPI
           + stdio fallback for standalone mode

Architecture:
  Agent (MCP Client) → JSON-RPC 2.0 → MCP Server → Engineering Tools
                                           ├── Engineers (16 rules + 5 calculators)
                                           ├── Knowledge Base (ChromaDB search)
                                           ├── File Parsers (Excel, PDF, Gerber)
                                           └── Report Generators
"""

import json
import asyncio
import logging
from typing import Dict, Any, List, Optional, Callable, Awaitable
from dataclasses import dataclass, field

logger = logging.getLogger("mcp-server")


# ============================================================
# MCP Types
# ============================================================

@dataclass
class MCPTool:
    """An MCP tool definition."""
    name: str
    description: str
    inputSchema: Dict[str, Any]  # JSON Schema for inputs
    handler: Callable[[Dict[str, Any]], Awaitable[str]]


@dataclass
class MCPServerCapabilities:
    """Server capabilities reported to clients."""
    tools: Dict[str, Any] = field(default_factory=lambda: {"listChanged": False})


@dataclass
class JSONRPCRequest:
    """A JSON-RPC 2.0 request."""
    jsonrpc: str = "2.0"
    id: Optional[int] = None
    method: str = ""
    params: Optional[Dict[str, Any]] = None


@dataclass
class JSONRPCResponse:
    """A JSON-RPC 2.0 response."""
    jsonrpc: str = "2.0"
    id: Optional[int] = None
    result: Optional[Any] = None
    error: Optional[Dict[str, Any]] = None


# ============================================================
# MCP Tool Registry — built-in tools
# ============================================================

def _build_tool_definitions() -> Dict[str, MCPTool]:
    """Build the complete MCP tool catalog from all engineering modules."""
    from agents.tools.real_tools import ALL_REAL_TOOLS

    tools = {}
    for name, (desc, schema, executor) in ALL_REAL_TOOLS.items():
        tools[name] = MCPTool(
            name=name,
            description=desc,
            inputSchema=schema,
            handler=executor,
        )
    return tools


# ============================================================
# MCP Server Implementation
# ============================================================

class MCPServer:
    """
    MCP Protocol Server — exposes engineering tools via JSON-RPC 2.0.

    Supports:
      - tools/list: Discover available tools
      - tools/call: Call a tool by name with arguments
      - initialize: Client handshake with capabilities negotiation
    """

    PROTOCOL_VERSION = "2024-11-05"
    SERVER_NAME = "ai-ee-copilot-mcp"
    SERVER_VERSION = "1.0.0"

    def __init__(self):
        self._tools: Dict[str, MCPTool] = {}
        self._clients: Dict[str, Any] = {}  # session_id → client info
        self._initialized = False
        self._request_counter = 0

    # ---- Tool Registration ----

    def register_tool(self, tool: MCPTool):
        """Register a tool with the server."""
        self._tools[tool.name] = tool

    def register_all_builtin_tools(self):
        """Register all built-in engineering tools."""
        builtin = _build_tool_definitions()
        for tool in builtin.values():
            self.register_tool(tool)
        logger.info(f"[MCP Server] Registered {len(builtin)} built-in tools")

    def list_tools(self) -> List[Dict[str, Any]]:
        """Return tool list in MCP format."""
        return [
            {
                "name": t.name,
                "description": t.description,
                "inputSchema": t.inputSchema,
            }
            for t in self._tools.values()
        ]

    # ---- JSON-RPC Message Handling ----

    async def handle_message(self, raw_message: str) -> str:
        """
        Handle a raw JSON-RPC message string.
        Returns the JSON-RPC response string.
        """
        try:
            request = json.loads(raw_message)
        except json.JSONDecodeError as e:
            return self._error_response(None, -32700, f"Parse error: {e}")

        # Check JSON-RPC version
        if request.get("jsonrpc") != "2.0":
            return self._error_response(
                request.get("id"), -32600, "Invalid Request: jsonrpc must be '2.0'"
            )

        method = request.get("method", "")
        params = request.get("params", {})
        req_id = request.get("id")

        # Route to handler
        try:
            if method == "initialize":
                result = await self._handle_initialize(params)
            elif method == "tools/list":
                result = await self._handle_tools_list(params)
            elif method == "tools/call":
                result = await self._handle_tools_call(params)
            elif method == "ping":
                result = {"pong": True}
            elif method == "notifications/initialized":
                # Client confirms initialization — no response needed
                return ""
            else:
                return self._error_response(req_id, -32601, f"Method not found: {method}")

            return self._success_response(req_id, result)

        except Exception as e:
            logger.exception(f"[MCP Server] Error handling method '{method}': {e}")
            return self._error_response(req_id, -32603, f"Internal error: {str(e)}")

    async def handle_message_dict(self, request: Dict[str, Any]) -> Dict[str, Any]:
        """Handle a parsed JSON-RPC request dict, return response dict."""
        raw = json.dumps(request)
        response_raw = await self.handle_message(raw)
        if not response_raw:
            return {}
        return json.loads(response_raw)

    # ---- MCP Handlers ----

    async def _handle_initialize(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Handle initialize request — client handshake."""
        client_info = params.get("clientInfo", {})
        client_name = client_info.get("name", "unknown")
        client_version = client_info.get("version", "0.0.0")

        logger.info(f"[MCP Server] Client connected: {client_name} v{client_version}")

        self._initialized = True

        return {
            "protocolVersion": self.PROTOCOL_VERSION,
            "serverInfo": {
                "name": self.SERVER_NAME,
                "version": self.SERVER_VERSION,
            },
            "capabilities": {
                "tools": {"listChanged": False},
            },
        }

    async def _handle_tools_list(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Return the list of available tools."""
        return {"tools": self.list_tools()}

    async def _handle_tools_call(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Call a specific tool with arguments."""
        tool_name = params.get("name", "")
        arguments = params.get("arguments", {})

        tool = self._tools.get(tool_name)
        if not tool:
            return {
                "content": [{"type": "text", "text": f"Tool not found: {tool_name}"}],
                "isError": True,
            }

        try:
            # Execute the tool
            logger.info(f"[MCP Server] Calling tool: {tool_name}")
            result_text = await tool.handler(arguments)

            return {
                "content": [{"type": "text", "text": result_text}],
                "isError": False,
            }
        except Exception as e:
            logger.exception(f"[MCP Server] Tool '{tool_name}' error: {e}")
            return {
                "content": [{"type": "text", "text": f"Tool error: {str(e)}"}],
                "isError": True,
            }

    # ---- Response Helpers ----

    def _success_response(self, req_id: Optional[int], result: Any) -> str:
        return json.dumps({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": result,
        }, ensure_ascii=False)

    def _error_response(self, req_id: Optional[int], code: int, message: str) -> str:
        return json.dumps({
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": code, "message": message},
        }, ensure_ascii=False)

    # ---- Health & Stats ----

    def get_stats(self) -> Dict[str, Any]:
        return {
            "name": self.SERVER_NAME,
            "version": self.SERVER_VERSION,
            "protocol": self.PROTOCOL_VERSION,
            "tool_count": len(self._tools),
            "tool_names": list(self._tools.keys()),
            "initialized": self._initialized,
        }


# ============================================================
# MCP Server Transport — SSE over HTTP (for FastAPI)
# ============================================================

class MCPSSETransport:
    """
    SSE transport for MCP — allows MCP clients to connect over HTTP/SSE.

    This wraps the MCPServer and provides:
      - POST /mcp/message  — send JSON-RPC request, get response
      - GET  /mcp/sse      — SSE stream for server→client notifications
      - GET  /mcp/tools    — convenience: list all tools
    """

    def __init__(self, server: MCPServer):
        self.server = server
        self._event_queues: Dict[str, asyncio.Queue] = {}
        self._session_counter = 0

    def create_session(self) -> str:
        """Create a new SSE session."""
        self._session_counter += 1
        session_id = f"mcp-session-{self._session_counter}"
        self._event_queues[session_id] = asyncio.Queue()
        return session_id

    def remove_session(self, session_id: str):
        """Remove an SSE session."""
        self._event_queues.pop(session_id, None)

    async def send_event(self, session_id: str, event: str, data: Any):
        """Send an event to a specific SSE session."""
        queue = self._event_queues.get(session_id)
        if queue:
            await queue.put({"event": event, "data": data})

    async def send_event_to_all(self, event: str, data: Any):
        """Broadcast an event to all connected SSE sessions."""
        for queue in self._event_queues.values():
            await queue.put({"event": event, "data": data})

    async def sse_stream(self, session_id: str):
        """Async generator yielding SSE events for a session."""
        queue = self._event_queues.get(session_id)
        if not queue:
            return

        try:
            # Send initial connection event
            yield f"event: connected\ndata: {json.dumps({'sessionId': session_id})}\n\n"

            while True:
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=30.0)
                    yield f"event: {msg['event']}\ndata: {json.dumps(msg['data'], ensure_ascii=False)}\n\n"
                except asyncio.TimeoutError:
                    # Send keepalive ping
                    yield f": keepalive\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            self.remove_session(session_id)


# ============================================================
# Global MCP Server Instance
# ============================================================

_mcp_server: Optional[MCPServer] = None
_mcp_transport: Optional[MCPSSETransport] = None


def get_mcp_server() -> MCPServer:
    """Get or create the global MCP server instance."""
    global _mcp_server
    if _mcp_server is None:
        _mcp_server = MCPServer()
        _mcp_server.register_all_builtin_tools()
    return _mcp_server


def get_mcp_transport() -> MCPSSETransport:
    """Get or create the global MCP transport instance."""
    global _mcp_transport
    if _mcp_transport is None:
        server = get_mcp_server()
        _mcp_transport = MCPSSETransport(server)
    return _mcp_transport
