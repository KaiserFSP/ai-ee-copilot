"""
Base Agent class and Agent execution loop — now with MCP Client integration.

Agents discover and call tools through the MCP (Model Context Protocol) server.
This decouples tool implementation from agent logic.
"""
import json
import asyncio
from typing import List, Dict, Any, Optional, AsyncIterator
from dataclasses import dataclass, field
from core.llm_client import (
    get_llm_client, BaseLLMClient, ToolDef, ToolCall, ToolResult, LLMResponse
)
from core.mcp_client import BaseMCPClient, DirectMCPClient, MCPToolDef


@dataclass
class AgentConfig:
    """Configuration for an agent."""
    name: str                      # e.g. "bom", "pcb", "test", "knowledge", "orchestrator"
    display_name: str              # e.g. "BOM管家"
    system_prompt: str             # The system prompt defining agent behavior
    mcp_client: Optional[BaseMCPClient] = None  # MCP client for tool access
    tool_filter: Optional[List[str]] = None     # Filter which tools this agent can use
    max_tool_rounds: int = 5       # Max tool-calling iterations
    temperature: float = 0.3


@dataclass
class AgentResult:
    """Result from an agent run."""
    agent_name: str
    content: str
    tool_calls_made: List[ToolCall] = field(default_factory=list)
    tool_results: List[ToolResult] = field(default_factory=list)
    tokens_used: int = 0
    error: Optional[str] = None


class BaseAgent:
    """Base agent with MCP-powered tool-calling loop."""

    def __init__(self, config: AgentConfig):
        self.config = config
        self.llm = get_llm_client()
        self._mcp: Optional[BaseMCPClient] = config.mcp_client
        self._cached_tools: Optional[List[MCPToolDef]] = None

    async def _get_mcp(self) -> BaseMCPClient:
        """Get or initialize the MCP client."""
        if self._mcp is None:
            self._mcp = DirectMCPClient()
        if not self._mcp.is_connected:
            await self._mcp.initialize()
        return self._mcp

    async def _get_tool_definitions(self) -> List[MCPToolDef]:
        """Get tool definitions from MCP server, filtered by agent permissions."""
        if self._cached_tools is not None:
            return self._cached_tools

        mcp = await self._get_mcp()
        all_tools = await mcp.list_tools()

        if self.config.tool_filter:
            allowed = set(self.config.tool_filter)
            all_tools = [t for t in all_tools if t.name in allowed]

        self._cached_tools = all_tools
        return all_tools

    def _mcp_tools_to_llm_format(self, mcp_tools: List[MCPToolDef]) -> List[ToolDef]:
        """Convert MCP tool definitions to LLM-compatible format."""
        return [
            ToolDef(
                name=t.name,
                description=t.description,
                input_schema=t.inputSchema,
            )
            for t in mcp_tools
        ]

    async def _execute_mcp_tool(
        self, tool_call: ToolCall
    ) -> ToolResult:
        """Execute a tool call through the MCP client."""
        mcp = await self._get_mcp()
        result = await mcp.call_tool(tool_call.name, tool_call.input)

        return ToolResult(
            tool_call_id=tool_call.id,
            content=result.content,
            is_error=not result.success,
        )

    def _build_messages(
        self,
        user_message: str,
        history: Optional[List[Dict[str, Any]]] = None,
        extra_context: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Build the message list for the LLM call."""
        messages = []

        system_content = self.config.system_prompt
        if extra_context:
            system_content += f"\n\n## 附加上下文信息\n{extra_context}"

        # Add MCP tool availability info to system prompt
        if self._cached_tools:
            tool_names = [t.name for t in self._cached_tools]
            system_content += f"\n\n## 可用工具 (通过MCP Server)\n你可以调用以下工具: {', '.join(tool_names)}\n使用 `tools/call` 方法来执行工具。"

        messages.append({"role": "system", "content": system_content})

        if history:
            messages.extend(history[-20:])

        messages.append({"role": "user", "content": user_message})
        return messages

    async def run(
        self,
        user_message: str,
        history: Optional[List[Dict[str, Any]]] = None,
        extra_context: Optional[str] = None,
    ) -> AgentResult:
        """Run the agent with MCP-powered tool-calling loop."""
        # Discover tools from MCP first
        mcp_tools = await self._get_tool_definitions()
        llm_tools = self._mcp_tools_to_llm_format(mcp_tools) if mcp_tools else None

        messages = self._build_messages(user_message, history, extra_context)

        tool_calls_made = []
        tool_results = []
        total_tokens = 0
        final_content = ""

        try:
            for round_num in range(self.config.max_tool_rounds + 1):
                response = await self.llm.chat(messages, tools=llm_tools)
                total_tokens += response.usage.get("input_tokens", 0)
                total_tokens += response.usage.get("output_tokens", 0)

                if response.tool_calls and round_num < self.config.max_tool_rounds:
                    assistant_content = []
                    for tc in response.tool_calls:
                        assistant_content.append({
                            "type": "tool_use",
                            "id": tc.id,
                            "name": tc.name,
                            "input": tc.input,
                        })
                    messages.append({"role": "assistant", "content": assistant_content})

                    tool_results_block = []
                    for tc in response.tool_calls:
                        # Execute through MCP
                        result = await self._execute_mcp_tool(tc)
                        tool_calls_made.append(tc)
                        tool_results.append(result)
                        tool_results_block.append({
                            "type": "tool_result",
                            "tool_use_id": tc.id,
                            "content": result.content,
                            "is_error": result.is_error,
                        })

                    messages.append({"role": "user", "content": tool_results_block})

                    if response.content:
                        final_content += response.content + "\n"
                else:
                    content = response.content or ""
                    if not content.strip() and not response.tool_calls:
                        print(f"[Agent:{self.config.name}] LLM returned empty response "
                              f"(stop_reason={response.stop_reason}, "
                              f"tokens_in={response.usage.get('input_tokens', 0)}, "
                              f"tokens_out={response.usage.get('output_tokens', 0)})")
                        final_content += ("(LLM 返回了空响应，请检查 API 配置或 cc-switch 代理是否正常工作)")

                    final_content += content
                    break
            else:
                final_content += "\n\n*(已达到最大工具调用轮数)*"
                if not final_content.strip():
                    final_content += "(Agent 执行完成但未生成有效内容)"

        except Exception as e:
            import traceback
            print(f"[Agent:{self.config.name}] Error: {e}")
            traceback.print_exc()
            return AgentResult(
                agent_name=self.config.name,
                content=final_content or f"处理出错: {str(e)}",
                tool_calls_made=tool_calls_made,
                tool_results=tool_results,
                tokens_used=total_tokens,
                error=str(e),
            )

        return AgentResult(
            agent_name=self.config.name,
            content=final_content,
            tool_calls_made=tool_calls_made,
            tool_results=tool_results,
            tokens_used=total_tokens,
        )

    async def run_stream(
        self,
        user_message: str,
        history: Optional[List[Dict[str, Any]]] = None,
        extra_context: Optional[str] = None,
    ) -> AsyncIterator[str]:
        """Run the agent with streaming output."""
        mcp_tools = await self._get_tool_definitions()
        llm_tools = self._mcp_tools_to_llm_format(mcp_tools) if mcp_tools else None

        messages = self._build_messages(user_message, history, extra_context)

        try:
            for round_num in range(self.config.max_tool_rounds + 1):
                response = await self.llm.chat(messages, tools=llm_tools)

                if response.tool_calls and round_num < self.config.max_tool_rounds:
                    assistant_content = []
                    for tc in response.tool_calls:
                        assistant_content.append({
                            "type": "tool_use",
                            "id": tc.id,
                            "name": tc.name,
                            "input": tc.input,
                        })
                    messages.append({"role": "assistant", "content": assistant_content})

                    tool_results_block = []
                    for tc in response.tool_calls:
                        result = await self._execute_mcp_tool(tc)
                        tool_results_block.append({
                            "type": "tool_result",
                            "tool_use_id": tc.id,
                            "content": result.content,
                            "is_error": result.is_error,
                        })
                        yield json.dumps({
                            "type": "tool_progress",
                            "tool": tc.name,
                            "status": "error" if result.is_error else "done",
                        }, ensure_ascii=False) + "\n"

                    messages.append({"role": "user", "content": tool_results_block})
                    if response.content:
                        yield response.content
                else:
                    async for chunk in self.llm.chat_stream(messages, tools=None):
                        yield chunk
                    break
            else:
                yield "\n\n*(已达到最大工具调用轮数)*"

        except Exception as e:
            yield f"\n\n错误: {str(e)}"
