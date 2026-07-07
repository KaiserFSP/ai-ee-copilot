"""
Multi-provider LLM client with unified interface.

Mode routing is handled by config.llm, NOT here:
  - mode=normal:    uses config.llm.provider + base_url + api_key directly
  - mode=cc-switch: config.llm.effective_* already points at 127.0.0.1:PORT
                    and forces Anthropic format; this module is agnostic.

This module only reads from:
  config.llm.effective_api_key
  config.llm.effective_base_url
  config.llm.effective_model
  config.llm.force_anthropic
"""

import json
from typing import AsyncIterator, Optional, List, Dict, Any
from dataclasses import dataclass
from config import config


@dataclass
class ToolDef:
    """Tool definition in Anthropic-compatible format."""
    name: str
    description: str
    input_schema: Dict[str, Any]


@dataclass
class ToolCall:
    """A tool call request from the LLM."""
    id: str
    name: str
    input: Dict[str, Any]


@dataclass
class ToolResult:
    """Result of a tool execution."""
    tool_call_id: str
    content: str
    is_error: bool = False


@dataclass
class LLMResponse:
    """Unified LLM response."""
    content: str
    tool_calls: List[ToolCall]
    stop_reason: str  # "end_turn" | "tool_use" | "max_tokens" | "stop"
    usage: Dict[str, int]


class BaseLLMClient:
    """Abstract base for LLM providers."""

    async def chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[ToolDef]] = None,
        stream: bool = False,
    ) -> LLMResponse:
        raise NotImplementedError

    async def chat_stream(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[ToolDef]] = None,
    ) -> AsyncIterator[str]:
        raise NotImplementedError

    @property
    def model_name(self) -> str:
        raise NotImplementedError


# ============================================================
# Anthropic Client
# ============================================================

class AnthropicClient(BaseLLMClient):
    """Anthropic Messages API client — uses config.llm.effective_*."""

    def __init__(self):
        import anthropic
        import httpx

        api_key = config.llm.effective_api_key or "sk-placeholder"
        base_url = config.llm.effective_base_url

        http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(600, connect=30),
            trust_env=False,
            http2=False,
            limits=httpx.Limits(max_keepalive_connections=1, max_connections=1),
        )

        client_kwargs = {
            "api_key": api_key,
            "max_retries": 1,
            "http_client": http_client,
        }
        if base_url:
            client_kwargs["base_url"] = base_url

        self.client = anthropic.AsyncAnthropic(**client_kwargs)
        self._model = config.llm.effective_model

        safe_key = api_key[:10] + "..." if len(api_key) > 10 else api_key
        mode_tag = "[cc-switch]" if config.llm.force_anthropic else "[normal]"
        print(f"[LLM] {mode_tag} Anthropic | model={self._model} | "
              f"endpoint={base_url or '(default)'} | key={safe_key}")

    @property
    def model_name(self) -> str:
        return self._model

    def _convert_tools(self, tools: Optional[List[ToolDef]]) -> Optional[List[Dict]]:
        if not tools:
            return None
        return [
            {"name": t.name, "description": t.description,
             "input_schema": t.input_schema}
            for t in tools
        ]

    async def chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[ToolDef]] = None,
        stream: bool = False,
    ) -> LLMResponse:
        kwargs = {
            "model": self._model,
            "max_tokens": config.llm.max_tokens,
            "messages": messages,
            "temperature": config.llm.temperature,
        }
        if tools:
            kwargs["tools"] = self._convert_tools(tools)

        response = await self.client.messages.create(**kwargs)

        content = ""
        tool_calls = []
        for block in response.content:
            if block.type == "text":
                content += (block.text or "")
            elif block.type == "thinking":
                pass  # DeepSeek / extended thinking blocks
            elif block.type == "tool_use":
                tool_calls.append(ToolCall(
                    id=block.id, name=block.name, input=block.input,
                ))

        return LLMResponse(
            content=content,
            tool_calls=tool_calls,
            stop_reason=response.stop_reason or "end_turn",
            usage={
                "input_tokens": response.usage.input_tokens if response.usage else 0,
                "output_tokens": response.usage.output_tokens if response.usage else 0,
            },
        )

    async def chat_stream(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[ToolDef]] = None,
    ) -> AsyncIterator[str]:
        kwargs = {
            "model": self._model,
            "max_tokens": config.llm.max_tokens,
            "messages": messages,
            "temperature": config.llm.temperature,
        }
        if tools:
            kwargs["tools"] = self._convert_tools(tools)

        async with self.client.messages.stream(**kwargs) as stream:
            async for text in stream.text_stream:
                yield text


# ============================================================
# OpenAI Client
# ============================================================

class OpenAIClient(BaseLLMClient):
    """OpenAI / OpenAI-compatible client."""

    def __init__(self):
        import openai
        self.client = openai.AsyncOpenAI(
            api_key=config.llm.effective_api_key,
            base_url=config.llm.effective_base_url,
        )
        self._model = config.llm.effective_model

    @property
    def model_name(self) -> str:
        return self._model

    def _convert_tools(self, tools: Optional[List[ToolDef]]) -> Optional[List[Dict]]:
        if not tools:
            return None
        return [
            {"type": "function", "function": {
                "name": t.name, "description": t.description,
                "parameters": t.input_schema,
            }}
            for t in tools
        ]

    async def chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[ToolDef]] = None,
        stream: bool = False,
    ) -> LLMResponse:
        kwargs = {
            "model": self._model,
            "messages": messages,
            "max_tokens": config.llm.max_tokens,
            "temperature": config.llm.temperature,
        }
        if tools:
            kwargs["tools"] = self._convert_tools(tools)

        response = await self.client.chat.completions.create(**kwargs)
        choice = response.choices[0]

        content = choice.message.content or ""
        tool_calls = []
        stop_reason = choice.finish_reason or "stop"

        if choice.message.tool_calls:
            for tc in choice.message.tool_calls:
                try:
                    input_data = json.loads(tc.function.arguments)
                except json.JSONDecodeError:
                    input_data = {}
                tool_calls.append(ToolCall(
                    id=tc.id, name=tc.function.name, input=input_data,
                ))
            stop_reason = "tool_use"

        return LLMResponse(
            content=content, tool_calls=tool_calls,
            stop_reason=stop_reason,
            usage={
                "input_tokens": response.usage.prompt_tokens if response.usage else 0,
                "output_tokens": response.usage.completion_tokens if response.usage else 0,
            },
        )

    async def chat_stream(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[ToolDef]] = None,
    ) -> AsyncIterator[str]:
        kwargs = {
            "model": self._model,
            "messages": messages,
            "max_tokens": config.llm.max_tokens,
            "temperature": config.llm.temperature,
            "stream": True,
        }
        if tools:
            kwargs["tools"] = self._convert_tools(tools)

        stream = await self.client.chat.completions.create(**kwargs)
        async for chunk in stream:
            if chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content


# ============================================================
# Factory
# ============================================================

def create_llm_client() -> BaseLLMClient:
    """
    Factory: create an LLM client.

    In cc-switch mode (config.llm.force_anthropic=True), ALWAYS creates
    an AnthropicClient regardless of config.llm.provider — the proxy
    expects Anthropic Messages API format.

    In normal mode, respects config.llm.provider.
    """
    if config.llm.force_anthropic:
        return AnthropicClient()

    provider = config.llm.provider
    if provider == "anthropic":
        return AnthropicClient()
    elif provider in ("openai", "custom"):
        return OpenAIClient()
    else:
        raise ValueError(f"Unknown LLM provider: {provider}")


# Global LLM client instance (lazy init)
_llm_client: Optional[BaseLLMClient] = None


def get_llm_client() -> BaseLLMClient:
    global _llm_client
    if _llm_client is None:
        _llm_client = create_llm_client()
    return _llm_client


def reset_llm_client():
    """Force-recreate the LLM client on next get_llm_client() call.
    Must be called after config.llm settings change at runtime (e.g. mode switch)."""
    global _llm_client
    _llm_client = None
