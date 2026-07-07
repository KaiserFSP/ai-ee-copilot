"""
Core module — LLM client, MCP client, error handling, caching, output enforcement.
"""
from core.llm_client import (
    get_llm_client, create_llm_client,
    ToolDef, ToolCall, ToolResult, LLMResponse,
    BaseLLMClient, AnthropicClient, OpenAIClient,
    LLMCircuitBreakerOpen,
)
from core.tool_registry import ToolRegistry, tool_registry  # Kept for backward compat
from core.mcp_client import (
    BaseMCPClient, DirectMCPClient, HTTPMCPClient,
    MCPToolDef, MCPCallResult, create_mcp_client,
    MCPConnectionError, MCPTimeoutError, MCPToolError,
)
from core.error_handler import (
    AppError, ErrorSeverity, RetryConfig, retry, with_retry,
    LLMErrorHandler, FileErrorHandler, AgentRecoveryManager, recovery_manager,
    CircuitBreaker, get_circuit_breaker,
)
from core.agent_cache import AgentCache, get_agent_cache
from core.output_enforcer import (
    SchemaValidator, OutputEnforcer, ConfidenceScorer, ConfidenceScore,
    get_schema_validator, get_output_enforcer, get_confidence_scorer,
    AGENT_SCHEMAS, EnforcedOutput,
)

__all__ = [
    # LLM
    "get_llm_client", "create_llm_client",
    "ToolDef", "ToolCall", "ToolResult", "LLMResponse",
    "BaseLLMClient", "AnthropicClient", "OpenAIClient",
    "LLMCircuitBreakerOpen",
    # Tools
    "ToolRegistry", "tool_registry",
    # Errors
    "AppError", "ErrorSeverity", "RetryConfig", "retry", "with_retry",
    "LLMErrorHandler", "FileErrorHandler", "AgentRecoveryManager", "recovery_manager",
    "CircuitBreaker", "get_circuit_breaker",
    # Cache
    "AgentCache", "get_agent_cache",
    # Output Enforcement
    "SchemaValidator", "OutputEnforcer", "ConfidenceScorer", "ConfidenceScore",
    "get_schema_validator", "get_output_enforcer", "get_confidence_scorer",
    "AGENT_SCHEMAS", "EnforcedOutput",
    # MCP Client
    "BaseMCPClient", "DirectMCPClient", "HTTPMCPClient",
    "MCPToolDef", "MCPCallResult", "create_mcp_client",
    "MCPConnectionError", "MCPTimeoutError", "MCPToolError",
]
