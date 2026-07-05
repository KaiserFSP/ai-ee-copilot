"""
Comprehensive error handling, retry, and recovery system.
"""
import asyncio
import functools
import time
import traceback
from typing import TypeVar, Callable, Any, Optional, Dict, List
from dataclasses import dataclass, field
from enum import Enum
import logging

logger = logging.getLogger("ai-ee-copilot")

T = TypeVar("T")


class ErrorSeverity(Enum):
    """Error severity levels."""
    TRANSIENT = "transient"     # Can be retried (network timeout, rate limit)
    RECOVERABLE = "recoverable"  # Can be handled gracefully (file not found, parse error)
    FATAL = "fatal"             # Cannot proceed (API key invalid, disk full)


@dataclass
class AppError(Exception):
    """Application-level error with structured context."""
    message: str
    code: str = "UNKNOWN"
    severity: ErrorSeverity = ErrorSeverity.RECOVERABLE
    details: Optional[Dict[str, Any]] = None
    cause: Optional[Exception] = None
    recoverable: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "error": self.message,
            "code": self.code,
            "severity": self.severity.value,
            "recoverable": self.recoverable,
            "details": self.details or {},
        }

    def to_user_message(self) -> str:
        """Generate a user-friendly Chinese error message."""
        messages = {
            "LLM_TIMEOUT": "AI服务响应超时，请检查网络连接后重试",
            "LLM_RATE_LIMIT": "AI服务请求过于频繁，请稍后重试",
            "LLM_AUTH_ERROR": "API Key无效或已过期，请在设置中重新配置",
            "LLM_QUOTA_EXCEEDED": "API配额已用尽，请检查账户余额",
            "FILE_NOT_FOUND": "文件不存在或已被移动",
            "FILE_PARSE_ERROR": "文件解析失败，请检查文件格式是否正确",
            "FILE_TOO_LARGE": "文件过大（超过50MB），请压缩后重试",
            "DB_ERROR": "本地数据读取失败，请重启应用",
            "VECTOR_STORE_ERROR": "知识库检索暂时不可用",
            "AGENT_EXECUTION_ERROR": "Agent执行出错，请重试或简化问题",
            "ORCHESTRATOR_ERROR": "任务调度失败，请尝试逐个提问",
            "CONFIG_ERROR": "配置错误，请检查设置",
            "NETWORK_ERROR": "网络连接失败，请检查网络设置",
            "PYTHON_BACKEND_ERROR": "后端服务异常，请重启应用",
        }
        return messages.get(self.code, self.message)


# ---- Retry Configuration ----
@dataclass
class RetryConfig:
    """Configuration for retry behavior."""
    max_retries: int = 3
    base_delay: float = 1.0     # seconds
    max_delay: float = 30.0
    backoff_multiplier: float = 2.0
    jitter: bool = True
    retryable_exceptions: tuple = (
        TimeoutError,
        ConnectionError,
        OSError,
    )

    def get_delay(self, attempt: int) -> float:
        """Calculate delay for given retry attempt with exponential backoff."""
        import random
        delay = min(
            self.base_delay * (self.backoff_multiplier ** attempt),
            self.max_delay,
        )
        if self.jitter:
            delay *= 0.5 + random.random()  # 50%-150% jitter
        return delay


DEFAULT_RETRY = RetryConfig()


async def retry(
    func: Callable[..., Any],
    *args,
    retry_config: Optional[RetryConfig] = None,
    error_code: str = "UNKNOWN",
    **kwargs,
) -> Any:
    """Execute a function with retry logic."""
    cfg = retry_config or DEFAULT_RETRY
    last_error = None

    for attempt in range(cfg.max_retries + 1):
        try:
            return await func(*args, **kwargs)
        except cfg.retryable_exceptions as e:
            last_error = e
            if attempt < cfg.max_retries:
                delay = cfg.get_delay(attempt)
                logger.warning(
                    f"[Retry] Attempt {attempt + 1}/{cfg.max_retries} failed: {e}. "
                    f"Retrying in {delay:.1f}s..."
                )
                await asyncio.sleep(delay)
            else:
                logger.error(f"[Retry] All {cfg.max_retries} attempts failed: {e}")

    raise AppError(
        message=f"操作失败，已重试{cfg.max_retries}次: {last_error}",
        code=error_code,
        severity=ErrorSeverity.TRANSIENT,
        cause=last_error,
    )


def with_retry(
    max_retries: int = 3,
    error_code: str = "UNKNOWN",
):
    """Decorator for retry logic on async functions."""
    config = RetryConfig(max_retries=max_retries)

    def decorator(func):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            return await retry(func, *args, retry_config=config, error_code=error_code, **kwargs)
        return wrapper
    return decorator


# ---- LLM Error Handler ----
class LLMErrorHandler:
    """Specialized error handler for LLM API calls."""

    @staticmethod
    def classify_error(error: Exception) -> AppError:
        """Classify LLM API errors into AppError types."""
        error_str = str(error).lower()

        if "timeout" in error_str or "timed out" in error_str:
            return AppError(
                message="AI服务响应超时",
                code="LLM_TIMEOUT",
                severity=ErrorSeverity.TRANSIENT,
                cause=error,
            )
        elif "rate_limit" in error_str or "429" in error_str:
            return AppError(
                message="请求过于频繁",
                code="LLM_RATE_LIMIT",
                severity=ErrorSeverity.TRANSIENT,
                cause=error,
            )
        elif "unauthorized" in error_str or "401" in error_str or "403" in error_str:
            return AppError(
                message="API Key无效",
                code="LLM_AUTH_ERROR",
                severity=ErrorSeverity.FATAL,
                recoverable=False,
                cause=error,
            )
        elif "quota" in error_str or "insufficient" in error_str:
            return AppError(
                message="API配额不足",
                code="LLM_QUOTA_EXCEEDED",
                severity=ErrorSeverity.FATAL,
                recoverable=False,
                cause=error,
            )
        elif "context_length" in error_str or "token" in error_str:
            return AppError(
                message="输入内容过长，请减少上下文或简化问题",
                code="LLM_CONTEXT_TOO_LONG",
                severity=ErrorSeverity.RECOVERABLE,
                cause=error,
            )
        else:
            return AppError(
                message=f"AI服务异常: {str(error)[:200]}",
                code="LLM_UNKNOWN_ERROR",
                severity=ErrorSeverity.TRANSIENT,
                cause=error,
            )

    @staticmethod
    async def safe_llm_call(
        llm_func: Callable,
        *args,
        max_retries: int = 3,
        **kwargs,
    ) -> Any:
        """Execute an LLM call with retry and error classification."""
        last_error = None
        for attempt in range(max_retries + 1):
            try:
                return await llm_func(*args, **kwargs)
            except Exception as e:
                last_error = e
                app_error = LLMErrorHandler.classify_error(e)

                if app_error.severity == ErrorSeverity.FATAL:
                    raise app_error

                if attempt < max_retries:
                    delay = min(2 ** attempt, 16)  # 1s, 2s, 4s, 8s, 16s
                    logger.warning(f"[LLM] Retry {attempt + 1}/{max_retries} after {delay}s: {app_error.message}")
                    await asyncio.sleep(delay)

        raise LLMErrorHandler.classify_error(last_error)


# ---- File Error Handler ----
class FileErrorHandler:
    """Error handler for file operations."""

    MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB
    SUPPORTED_FORMATS = {
        'bom': ['.xlsx', '.xls', '.csv'],
        'cdf': ['.pdf', '.xlsx'],
        'pcb': ['.png', '.jpg', '.jpeg', '.gbr', '.zip'],
        'test_report': ['.pdf'],
        'datasheet': ['.pdf'],
    }

    @classmethod
    def validate_file(cls, file_path: str, expected_type: str = None) -> None:
        """Validate a file before processing."""
        import os
        from pathlib import Path

        path = Path(file_path)

        if not path.exists():
            raise AppError(
                message=f"文件不存在: {file_path}",
                code="FILE_NOT_FOUND",
                severity=ErrorSeverity.RECOVERABLE,
            )

        file_size = path.stat().st_size
        if file_size > cls.MAX_FILE_SIZE:
            raise AppError(
                message=f"文件过大 ({file_size / 1024 / 1024:.1f}MB)，最大支持50MB",
                code="FILE_TOO_LARGE",
                severity=ErrorSeverity.RECOVERABLE,
            )

        if file_size == 0:
            raise AppError(
                message="文件为空",
                code="FILE_EMPTY",
                severity=ErrorSeverity.RECOVERABLE,
            )

        if expected_type and expected_type in cls.SUPPORTED_FORMATS:
            ext = path.suffix.lower()
            if ext not in cls.SUPPORTED_FORMATS[expected_type]:
                raise AppError(
                    message=f"文件格式不支持，期望: {cls.SUPPORTED_FORMATS[expected_type]}",
                    code="FILE_FORMAT_ERROR",
                    severity=ErrorSeverity.RECOVERABLE,
                    details={"expected": cls.SUPPORTED_FORMATS[expected_type], "got": ext},
                )


# ---- Agent Error Recovery ----
@dataclass
class AgentRecoveryState:
    """Tracks agent execution state for recovery."""
    agent_name: str
    attempts: int = 0
    max_attempts: int = 3
    partial_results: List[Dict[str, Any]] = field(default_factory=list)
    errors: List[AppError] = field(default_factory=list)
    is_partial_success: bool = False


class AgentRecoveryManager:
    """Manages agent error recovery and graceful degradation."""

    def __init__(self):
        self.states: Dict[str, AgentRecoveryState] = {}

    def get_state(self, agent_name: str) -> AgentRecoveryState:
        if agent_name not in self.states:
            self.states[agent_name] = AgentRecoveryState(agent_name=agent_name)
        return self.states[agent_name]

    def record_attempt(self, agent_name: str, success: bool, result: Any = None, error: AppError = None):
        """Record an agent execution attempt."""
        state = self.get_state(agent_name)
        state.attempts += 1
        if success and result:
            state.partial_results.append(result)
            state.is_partial_success = True
        if error:
            state.errors.append(error)

    def can_retry(self, agent_name: str) -> bool:
        """Check if agent can be retried."""
        state = self.get_state(agent_name)
        if state.attempts >= state.max_attempts:
            return False
        # Don't retry fatal errors
        if state.errors and any(e.severity == ErrorSeverity.FATAL for e in state.errors):
            return False
        return True

    def get_fallback_strategy(self, agent_name: str) -> str:
        """Get the fallback strategy for a failing agent."""
        fallbacks = {
            "bom": "使用模板化BOM检查清单，请手动核对以下项目...",
            "pcb": "使用PCB设计Checklist，请逐项检查...",
            "test": "请使用标准5W2H模板手动分析...",
            "knowledge": "请描述具体问题，我将基于通用知识回答...",
            "orchestrator": "无法完成多Agent调度，请逐个提问...",
        }
        return fallbacks.get(agent_name, "服务暂时不可用，请稍后重试")

    def build_recovery_response(self, agent_name: str) -> Dict[str, Any]:
        """Build a graceful degradation response."""
        state = self.get_state(agent_name)
        return {
            "status": "partial" if state.is_partial_success else "failed",
            "agent_name": agent_name,
            "attempts": state.attempts,
            "partial_results": state.partial_results,
            "fallback_message": self.get_fallback_strategy(agent_name),
            "errors": [e.to_dict() for e in state.errors],
        }


# Global recovery manager
recovery_manager = AgentRecoveryManager()


# ---- Circuit Breaker ----
@dataclass
class CircuitBreaker:
    """Circuit breaker to prevent cascading failures."""
    name: str
    failure_threshold: int = 5
    recovery_timeout: float = 60.0  # seconds

    _failure_count: int = 0
    _last_failure_time: float = 0.0
    _is_open: bool = False

    def record_failure(self):
        """Record a failure."""
        self._failure_count += 1
        self._last_failure_time = time.time()
        if self._failure_count >= self.failure_threshold:
            self._is_open = True
            logger.warning(f"[CircuitBreaker] {self.name} OPEN after {self._failure_count} failures")

    def record_success(self):
        """Record a success — reset the breaker."""
        self._failure_count = 0
        self._is_open = False

    def is_allowed(self) -> bool:
        """Check if the request is allowed through."""
        if not self._is_open:
            return True

        # Check if recovery timeout has elapsed
        if time.time() - self._last_failure_time > self.recovery_timeout:
            self._is_open = False
            self._failure_count = 0
            logger.info(f"[CircuitBreaker] {self.name} HALF-OPEN, allowing trial request")
            return True

        return False

    @property
    def status(self) -> str:
        if not self._is_open:
            return "closed"
        if self.is_allowed():
            return "half-open"
        return "open"


# Global circuit breakers for each LLM provider
_circuit_breakers: Dict[str, CircuitBreaker] = {
    "anthropic": CircuitBreaker(name="anthropic", failure_threshold=5),
    "openai": CircuitBreaker(name="openai", failure_threshold=5),
    "custom": CircuitBreaker(name="custom", failure_threshold=5),
}


def get_circuit_breaker(provider: str) -> CircuitBreaker:
    """Get or create a circuit breaker for a provider."""
    if provider not in _circuit_breakers:
        _circuit_breakers[provider] = CircuitBreaker(name=provider)
    return _circuit_breakers[provider]
