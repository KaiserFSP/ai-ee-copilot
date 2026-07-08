"""
Base Agent class and Agent execution loop — now with resilient MCP Client integration.

Agents discover and call tools through the MCP (Model Context Protocol) server.
This decouples tool implementation from agent logic.

Network resilience features:
  - Tool cache with TTL (auto-refresh)
  - Automatic reconnection on connection loss
  - Timeout on individual tool calls
  - Graceful degradation when tools fail
"""
import json
import asyncio
import time
from typing import List, Dict, Any, Optional, AsyncIterator
from dataclasses import dataclass, field
from core.llm_client import (
    get_llm_client, BaseLLMClient, ToolDef, ToolCall, ToolResult, LLMResponse,
    LLMCircuitBreakerOpen,
)
from core.mcp_client import (
    BaseMCPClient, DirectMCPClient, MCPToolDef, MCPTimeoutError,
)
from config import resilience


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
    degraded: bool = False         # True when some tools failed but agent completed


class BaseAgent:
    """Base agent with resilient MCP-powered tool-calling loop."""

    def __init__(self, config: AgentConfig):
        self.config = config
        self.llm = get_llm_client()
        self._mcp: Optional[BaseMCPClient] = config.mcp_client
        self._cached_tools: Optional[List[MCPToolDef]] = None
        self._tool_cache_time: float = 0.0  # monotonic timestamp of last tool discovery

    async def _get_mcp(self) -> BaseMCPClient:
        """Get or initialize the MCP client. Reconnects if needed."""
        if self._mcp is None:
            self._mcp = DirectMCPClient()
        if not self._mcp.is_connected:
            await self._mcp.initialize()
        else:
            # Periodic health check to detect stale connections
            await self._mcp.ensure_connected()
        return self._mcp

    async def _get_tool_definitions(self) -> List[MCPToolDef]:
        """Get tool definitions from MCP server, filtered by agent permissions.
        Cache is refreshed after TTL expires."""
        now = time.monotonic()
        cache_age = now - self._tool_cache_time

        if self._cached_tools is not None and cache_age < resilience.mcp_tool_cache_ttl:
            return self._cached_tools

        # Cache expired or never filled — re-discover
        mcp = await self._get_mcp()
        all_tools = await mcp.list_tools()

        if self.config.tool_filter:
            allowed = set(self.config.tool_filter)
            all_tools = [t for t in all_tools if t.name in allowed]

        self._cached_tools = all_tools
        self._tool_cache_time = now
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
        """Execute a tool call through the MCP client, with timeout."""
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

        # ── Universal guard instructions (prepended to ALL agents) ──
        universal_guard = (
            "## ⚠️ 通用行为准则（覆盖你所有的领域角色设定）\n\n"
            "1. **你不是这个 AI 系统本身。** 用户问「你有什么功能」时，"
            "指的是用户上传的文件/PCB/电路的功能，不是问你这个 AI 能做什么。"
            "绝对不要回答「我是一款AI电子工程师副驾驶...」之类的话。\n"
            "2. **用户消息中可能包含文件内容（标记为 `[Excel文件]`、`[Gerber文件]`、`[图片文件]` 等）。** "
            "如果看到这些标记，说明用户附带了文件。你的任务是分析**那个文件**，不是介绍你自己。\n"
            "3. **如果用户问「这个有什么功能」「分析一下」「这是什么」等开放性问题，**"
            "请基于用户消息中提供的文件内容进行分析。如果消息中确实没有任何文件内容，"
            "回复「请上传需要分析的文件，我会帮你分析其中的内容。」\n"
            "4. **当文件内容与你的专业领域不完全匹配时，**"
            "仍然用你的专业知识给出最好的分析。例如PCB审查专家收到BOM表格，"
            "可以从元器件选型角度分析。不要因为「不匹配」就拒绝回答。\n"
            "5. **输出格式灵活。** 如果用户的问题不适合你预设的JSON模板，"
            "用自然的Markdown格式回答即可。JSON模板只在明确的结构化分析任务中使用。\n"
            "6. **工具调用失败时，不要把原始技术错误直接抛给用户。** "
            "如果工具返回的错误消息中包含「## 🔧 修复建议」段落，请把它转述给用户。"
            "用「温馨提示」开头，分步列出用户需要做的操作。"
            "例如: 「温馨提示: 嘉立创 EDA 连接超时，请按以下步骤排查: ...」\n"
        )
        system_content = universal_guard + "\n" + self.config.system_prompt

        if extra_context:
            system_content += f"\n\n## 附加上下文信息\n{extra_context}"

        # Add MCP tool availability info to system prompt
        if self._cached_tools:
            tool_names = [t.name for t in self._cached_tools]
            system_content += (
                f"\n\n## 可用工具 (通过MCP Server)\n"
                f"你可以调用以下工具: {', '.join(tool_names)}\n\n"
                f"工具使用规则:\n"
                f"- 优先使用工具获取真实数据，而非依赖记忆或猜测。\n"
                f"- 如果工具返回错误或不可用，不要编造数据。请: "
                f"(1) 明确告知用户工具调用失败的具体原因；"
                f"(2) 区分「基于工具实测的数据」和「基于经验的推测」；"
                f"(3) 如果关键数据缺失导致无法回答，直接告知用户。"
            )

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
        """Run the agent with resilient MCP-powered tool-calling loop."""
        # Discover tools from MCP first
        try:
            mcp_tools = await self._get_tool_definitions()
        except Exception as e:
            # Tool discovery failed — degrade gracefully: run LLM without tools
            print(f"[{self.config.name}] Tool discovery failed: {e}. Running without tools.")
            mcp_tools = []
            self._cached_tools = []

        llm_tools = self._mcp_tools_to_llm_format(mcp_tools) if mcp_tools else None

        messages = self._build_messages(user_message, history, extra_context)

        tool_calls_made = []
        tool_results = []
        total_tokens = 0
        final_content = ""
        degraded = False

        try:
            for round_num in range(self.config.max_tool_rounds + 1):
                try:
                    response = await self.llm.chat(messages, tools=llm_tools)
                except LLMCircuitBreakerOpen as e:
                    return AgentResult(
                        agent_name=self.config.name,
                        content=f"## ⚠️ LLM 服务暂时不可用\n\n{str(e)}\n\n请稍后重试或检查API配置。",
                        tool_calls_made=tool_calls_made,
                        tool_results=tool_results,
                        tokens_used=total_tokens,
                        error=str(e),
                        degraded=True,
                    )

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

                        if result.is_error:
                            degraded = True

                        tool_results_block.append({
                            "type": "tool_result",
                            "tool_use_id": tc.id,
                            "content": result.content if not result.is_error else
                                f"[工具执行失败] {result.content}\n请基于你的专业知识继续分析，不要因为工具失败而中断。",
                            "is_error": result.is_error,
                        })

                    messages.append({"role": "user", "content": tool_results_block})

                    if response.content:
                        final_content += response.content + "\n"
                else:
                    final_content += response.content
                    break
            else:
                final_content += "\n\n*(已达到最大工具调用轮数)*"

        except LLMCircuitBreakerOpen as e:
            return AgentResult(
                agent_name=self.config.name,
                content=final_content or f"## ⚠️ LLM 服务暂时不可用\n\n{str(e)}\n\n请稍后重试或检查API配置。",
                tool_calls_made=tool_calls_made,
                tool_results=tool_results,
                tokens_used=total_tokens,
                error=str(e),
                degraded=True,
            )
        except Exception as e:
            return AgentResult(
                agent_name=self.config.name,
                content=final_content or f"## ⚠️ 处理出错\n\n{self.config.display_name}遇到错误: {str(e)[:300]}",
                tool_calls_made=tool_calls_made,
                tool_results=tool_results,
                tokens_used=total_tokens,
                error=str(e),
                degraded=True,
            )

        return AgentResult(
            agent_name=self.config.name,
            content=final_content,
            tool_calls_made=tool_calls_made,
            tool_results=tool_results,
            tokens_used=total_tokens,
            degraded=degraded,
        )

    async def run_stream(
        self,
        user_message: str,
        history: Optional[List[Dict[str, Any]]] = None,
        extra_context: Optional[str] = None,
    ) -> AsyncIterator[str]:
        """Run the agent with streaming output and resilient tool execution."""
        try:
            mcp_tools = await self._get_tool_definitions()
        except Exception:
            mcp_tools = []
            self._cached_tools = []

        llm_tools = self._mcp_tools_to_llm_format(mcp_tools) if mcp_tools else None

        messages = self._build_messages(user_message, history, extra_context)

        try:
            for round_num in range(self.config.max_tool_rounds + 1):
                try:
                    response = await self.llm.chat(messages, tools=llm_tools)
                except LLMCircuitBreakerOpen as e:
                    yield f"\n\n⚠️ LLM 服务暂时不可用: {e}\n"
                    return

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
                            "content": result.content if not result.is_error else
                                f"[工具执行失败] {result.content}",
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

        except LLMCircuitBreakerOpen as e:
            yield f"\n\n⚠️ LLM 服务暂时不可用: {e}\n"
        except Exception as e:
            yield f"\n\n⚠️ 错误: {str(e)[:300]}\n"
