"""
MCP Client — used by agents to discover and call tools on the MCP Server.

Each agent gets its own MCP client instance. The client:
  1. Connects to the MCP server (in-process or HTTP)
  2. Discovers available tools via tools/list
  3. Calls tools via tools/call
  4. Handles reconnection and errors

Supports two transport modes:
  - INJECT: Direct Python object call (fastest, used in-process)
  - HTTP:  HTTP POST to the MCP/SSE endpoint (used for local or remote)
"""

import json
import asyncio
import logging
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field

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

    async def initialize(self) -> bool:
        """Get server reference and discover tools."""
        from mcp_server import get_mcp_server
        self._server = get_mcp_server()

        # Discover tools
        response = await self._server.handle_message_dict({
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "tools/list",
            "params": {},
        })

        tools_data = response.get("result", {}).get("tools", [])
        for t in tools_data:
            self._tools[t["name"]] = MCPToolDef(
                name=t["name"],
                description=t.get("description", ""),
                inputSchema=t.get("inputSchema", {}),
            )

        self._connected = True
        logger.info(f"[MCP Client] Initialized, discovered {len(self._tools)} tools")
        return True

    async def list_tools(self) -> List[MCPToolDef]:
        if not self._connected:
            await self.initialize()
        return list(self._tools.values())

    async def call_tool(self, name: str, arguments: Dict[str, Any]) -> MCPCallResult:
        if not self._connected:
            await self.initialize()

        try:
            response = await self._server.handle_message_dict({
                "jsonrpc": "2.0",
                "id": self._next_id(),
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            })

            result = response.get("result", {})
            content_blocks = result.get("content", [])
            is_error = result.get("isError", False)

            # Extract text from content blocks
            text = ""
            for block in content_blocks:
                if block.get("type") == "text":
                    text += block.get("text", "")

            return MCPCallResult(
                success=not is_error,
                content=text,
                tool_name=name,
                error=text if is_error else None,
            )
        except Exception as e:
            return MCPCallResult(
                success=False,
                content="",
                tool_name=name,
                error=str(e),
            )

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

    async def _ensure_session(self):
        if self._session is None:
            import aiohttp
            self._session = aiohttp.ClientSession()

    async def initialize(self) -> bool:
        await self._ensure_session()

        try:
            # Initialize handshake
            init_response = await self._post_json({
                "jsonrpc": "2.0",
                "id": self._next_id(),
                "method": "initialize",
                "params": {
                    "clientInfo": {
                        "name": "ai-ee-copilot-agent",
                        "version": "1.0.0",
                    },
                },
            })

            if "error" in init_response:
                logger.error(f"[MCP Client] Initialize failed: {init_response['error']}")
                return False

            # Discover tools
            tools_response = await self._post_json({
                "jsonrpc": "2.0",
                "id": self._next_id(),
                "method": "tools/list",
                "params": {},
            })

            tools_data = tools_response.get("result", {}).get("tools", [])
            for t in tools_data:
                self._tools[t["name"]] = MCPToolDef(
                    name=t["name"],
                    description=t.get("description", ""),
                    inputSchema=t.get("inputSchema", {}),
                )

            self._connected = True
            logger.info(f"[MCP Client] HTTP client initialized, {len(self._tools)} tools")
            return True

        except Exception as e:
            logger.error(f"[MCP Client] HTTP init failed: {e}")
            return False

    async def list_tools(self) -> List[MCPToolDef]:
        if not self._connected:
            await self.initialize()
        return list(self._tools.values())

    async def call_tool(self, name: str, arguments: Dict[str, Any]) -> MCPCallResult:
        if not self._connected:
            await self.initialize()

        try:
            response = await self._post_json({
                "jsonrpc": "2.0",
                "id": self._next_id(),
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            })

            if "error" in response:
                return MCPCallResult(
                    success=False, content="", tool_name=name,
                    error=response["error"].get("message", "Unknown error"),
                )

            result = response.get("result", {})
            content_blocks = result.get("content", [])
            is_error = result.get("isError", False)

            text = ""
            for block in content_blocks:
                if block.get("type") == "text":
                    text += block.get("text", "")

            return MCPCallResult(
                success=not is_error,
                content=text,
                tool_name=name,
                error=text if is_error else None,
            )
        except Exception as e:
            return MCPCallResult(success=False, content="", tool_name=name, error=str(e))

    async def _post_json(self, data: Dict[str, Any]) -> Dict[str, Any]:
        await self._ensure_session()
        async with self._session.post(
            f"{self.base_url}/mcp/message",
            json=data,
            timeout=aiohttp.ClientTimeout(total=60),
        ) as resp:
            return await resp.json()

    @property
    def is_connected(self) -> bool:
        return self._connected

    def _next_id(self) -> int:
        self._request_id += 1
        return self._request_id

    async def close(self):
        if self._session:
            await self._session.close()
            self._session = None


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
