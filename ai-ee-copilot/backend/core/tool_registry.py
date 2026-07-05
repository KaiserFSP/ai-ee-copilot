"""
Tool Registry — manages tool definitions and their executors.
"""
from typing import Dict, List, Callable, Optional, Any, Awaitable
from core.llm_client import ToolDef, ToolCall, ToolResult
import traceback


# Tool executor signature: async (input: dict) -> str
ToolExecutor = Callable[[Dict[str, Any]], Awaitable[str]]


class ToolRegistry:
    """Registry for agent tools."""

    def __init__(self):
        self._tools: Dict[str, ToolDef] = {}
        self._executors: Dict[str, ToolExecutor] = {}

    def register(
        self,
        name: str,
        description: str,
        input_schema: Dict[str, Any],
        executor: ToolExecutor,
    ):
        """Register a tool with its executor."""
        self._tools[name] = ToolDef(
            name=name,
            description=description,
            input_schema=input_schema,
        )
        self._executors[name] = executor

    def get_definitions(self) -> List[ToolDef]:
        """Get all registered tool definitions."""
        return list(self._tools.values())

    def get_definition(self, name: str) -> Optional[ToolDef]:
        return self._tools.get(name)

    async def execute(self, tool_call: ToolCall) -> ToolResult:
        """Execute a tool call and return the result."""
        executor = self._executors.get(tool_call.name)
        if not executor:
            return ToolResult(
                tool_call_id=tool_call.id,
                content=f"Error: Unknown tool '{tool_call.name}'",
                is_error=True,
            )

        try:
            result = await executor(tool_call.input)
            return ToolResult(
                tool_call_id=tool_call.id,
                content=str(result),
                is_error=False,
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=tool_call.id,
                content=f"Tool execution error: {str(e)}\n{traceback.format_exc()}",
                is_error=True,
            )


# Global registry
tool_registry = ToolRegistry()
