"""
Multi-provider LLM client with unified interface.
Supports Anthropic, OpenAI, and custom OpenAI-compatible APIs.
Supports cc switch and other HTTP proxies via environment variables.
"""
import json
import os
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


class AnthropicClient(BaseLLMClient):
    """Anthropic Claude client — with cc switch proxy auto-fallback."""

    def __init__(self):
        import anthropic
        import httpx

        api_key = config.llm.api_key
        base_url = config.llm.base_url

        if not api_key:
            api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not base_url:
            base_url = os.environ.get("ANTHROPIC_BASE_URL") or None
        if not api_key:
            api_key = os.environ.get("ANTHROPIC_AUTH_TOKEN", "")
        if not api_key:
            api_key = "sk-placeholder"

        http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(600, connect=30),
            trust_env=False,
            http2=False,
            limits=httpx.Limits(max_keepalive_connections=1, max_connections=1),
        )

        self._http_client = http_client
        self._api_key = api_key
        self._base_url = base_url
        self._model = config.llm.model

        # Build primary client
        client_kwargs = {"api_key": api_key, "max_retries": 1, "http_client": http_client}
        if base_url:
            client_kwargs["base_url"] = base_url
        self.client = anthropic.AsyncAnthropic(**client_kwargs)

        # Build fallback client if configured (direct DeepSeek when cc switch proxy fails)
        self._fallback_client = None
        fb_url = config.llm.fallback_base_url
        fb_key = config.llm.fallback_api_key
        fb_model = config.llm.fallback_model
        if fb_url and base_url and "127.0.0.1" in str(base_url):
            fb_key = fb_key or api_key
            if "PROXY_MANAGED" not in fb_key:
                fb_kwargs = {"api_key": fb_key, "max_retries": 1, "http_client": httpx.AsyncClient(trust_env=False, timeout=60)}
                fb_kwargs["base_url"] = fb_url
                self._fallback_client = anthropic.AsyncAnthropic(**fb_kwargs)
                self._fallback_model = fb_model or self._model
                print(f"[LLM] Fallback ready: {fb_url} model={self._fallback_model}")

        print(f"[LLM] {self._model} | endpoint={base_url or 'https://api.anthropic.com'}")

        # Log
        safe_key = api_key[:10] + "..." if len(api_key) > 10 else api_key
        print(f"[LLM] Anthropic | model={self._model} | key={safe_key}")
        print(f"[LLM] endpoint={base_url or 'https://api.anthropic.com'}")

    @property
    def model_name(self) -> str:
        return self._model

    def _convert_tools(self, tools: Optional[List[ToolDef]]) -> Optional[List[Dict]]:
        if not tools:
            return None
        return [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.input_schema,
            }
            for t in tools
        ]

    async def _do_chat(self, client, model: str, messages, tools):
        """Execute a single chat call with the given client."""
        kwargs = {
            "model": model,
            "max_tokens": config.llm.max_tokens,
            "messages": messages,
            "temperature": config.llm.temperature,
        }
        if tools:
            kwargs["tools"] = self._convert_tools(tools)

        response = await client.messages.create(**kwargs)

        content = ""
        tool_calls = []
        stop_reason = response.stop_reason or "end_turn"

        for block in response.content:
            if block.type == "text":
                content += (block.text or "")
            elif block.type == "thinking":
                pass  # skip DeepSeek thinking blocks
            elif block.type == "tool_use":
                tool_calls.append(ToolCall(
                    id=block.id, name=block.name, input=block.input,
                ))

        return LLMResponse(
            content=content, tool_calls=tool_calls, stop_reason=stop_reason,
            usage={
                "input_tokens": response.usage.input_tokens if response.usage else 0,
                "output_tokens": response.usage.output_tokens if response.usage else 0,
            },
        )

    async def chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[ToolDef]] = None,
        stream: bool = False,
    ) -> LLMResponse:
        # Try primary client first
        try:
            return await self._do_chat(self.client, self._model, messages, tools)
        except Exception as primary_err:
            err_type = type(primary_err).__name__
            err_msg = str(primary_err)
            is_connection_failure = any(kw in err_type.lower() + err_msg.lower()
                for kw in ["connection", "read", "timeout", "502", "503",
                           "server disconnected", "remote protocol"])

            if is_connection_failure and self._fallback_client:
                print(f"[LLM] Primary failed ({err_type}), trying fallback...")
                try:
                    return await self._do_chat(
                        self._fallback_client, self._fallback_model,
                        messages, tools,
                    )
                except Exception as fallback_err:
                    print(f"[LLM] Fallback also failed: {type(fallback_err).__name__}")
                    raise primary_err  # Raise original, not fallback error
            raise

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


class OpenAIClient(BaseLLMClient):
    """OpenAI / OpenAI-compatible client."""

    def __init__(self):
        import openai
        base_url = config.llm.base_url or None
        self.client = openai.AsyncOpenAI(
            api_key=config.llm.api_key,
            base_url=base_url,
        )
        self._model = config.llm.model

    @property
    def model_name(self) -> str:
        return self._model

    def _convert_tools(self, tools: Optional[List[ToolDef]]) -> Optional[List[Dict]]:
        if not tools:
            return None
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.input_schema,
                },
            }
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
                    id=tc.id,
                    name=tc.function.name,
                    input=input_data,
                ))
            stop_reason = "tool_use"

        return LLMResponse(
            content=content,
            tool_calls=tool_calls,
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


def create_llm_client() -> BaseLLMClient:
    """Factory: create LLM client based on config."""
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
