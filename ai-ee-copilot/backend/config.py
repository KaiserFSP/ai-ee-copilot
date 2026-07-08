"""
Application configuration management.

Two LLM modes (user-selectable in settings UI):

  Mode 1 — "normal"
    Standard API config. Requests go wherever provider/api_key/base_url say.
    Works with Anthropic, OpenAI, and custom OpenAI-compatible backends.

  Mode 2 — "cc-switch" (cc switch proxy)
    Forces Anthropic Messages API format, routes ALL requests to a local
    proxy (default http://127.0.0.1:15721). The proxy handles model mapping,
    API key injection, and response translation transparently.

    The proxy port is user-configurable via LLM_PROXY_PORT env var or the
    settings UI.  Model selection still works — the proxy translates model
    names to the actual upstream backend.

Design principle
----------------
  config.llm is the SINGLE source of truth.
  llm_client.py does NOT read env vars or guess the mode — it just reads
  config.llm.effective_base_url / effective_api_key / effective_model.
"""

import os
import json
from pathlib import Path
from typing import Optional
from pydantic_settings import BaseSettings

DEFAULT_PROXY_PORT = 15721


class LLMConfig(BaseSettings):
    # ── core fields (used in BOTH modes) ──────────────────────
    provider: str = "anthropic"       # "anthropic" | "openai" | "custom"
    api_key: str = ""                 # user's own key (normal mode)
    model: str = "claude-sonnet-5"    # model name sent in API requests
    max_tokens: int = 8192
    temperature: float = 0.3

    # ── mode switch ───────────────────────────────────────────
    mode: str = "normal"              # "normal" | "cc-switch"
    proxy_port: int = DEFAULT_PROXY_PORT   # only used in cc-switch mode

    # ── normal-mode optional overrides ────────────────────────
    base_url: Optional[str] = None    # custom endpoint (normal mode)

    model_config = {"env_prefix": "LLM_", "extra": "allow"}

    def __init__(self, **kwargs):
        # ---- Read cc switch settings.json for env-var seeding ----
        claude_settings_path = Path.home() / ".claude" / "settings.json"
        if claude_settings_path.exists():
            try:
                with open(claude_settings_path, "r", encoding="utf-8") as f:
                    cc_data = json.load(f)
                cc_env = cc_data.get("env", {})
            except Exception:
                cc_env = {}
        else:
            cc_env = {}

        # Seed os.environ from cc switch settings (so user's .env can override)
        for key in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY",
                     "ANTHROPIC_BASE_URL", "ANTHROPIC_MODEL",
                     "ANTHROPIC_DEFAULT_SONNET_MODEL"):
            if key in cc_env and cc_env[key]:
                os.environ.setdefault(key, cc_env[key])

        super().__init__(**kwargs)

        # ---- post-init: derive effective values based on mode ----
        self._apply_mode()

    def _apply_mode(self):
        """
        Compute effective_* properties from the current mode.
        Called during __init__ and whenever mode/proxy_port change at runtime.
        """
        if self.mode == "cc-switch":
            proxy_url = f"http://127.0.0.1:{self.proxy_port}"
            self._effective_base_url = proxy_url
            self._effective_api_key = "PROXY_MANAGED"
            self._effective_model = self.model  # proxy handles translation
            self._force_anthropic = True
            print(f"[Config] cc-switch mode: {proxy_url}  (model={self.model})")
        else:
            # normal mode
            self._effective_base_url = self.base_url
            self._effective_api_key = self.api_key
            self._effective_model = self.model
            self._force_anthropic = False
            print(f"[Config] normal mode: provider={self.provider}  "
                  f"model={self.model}  "
                  f"endpoint={self.base_url or '(default)'}")

    # ── effective properties (use these, NOT the raw fields) ──

    @property
    def effective_base_url(self) -> Optional[str]:
        return self._effective_base_url

    @property
    def effective_api_key(self) -> str:
        return self._effective_api_key

    @property
    def effective_model(self) -> str:
        return self._effective_model

    @property
    def force_anthropic(self) -> bool:
        """True in cc-switch mode — forces Anthropic SDK format."""
        return self._force_anthropic

    # ── dict helpers (for save/load) ──────────────────────────

    def to_dict(self) -> dict:
        return {
            "provider": self.provider,
            "api_key": self.api_key,
            "model": self.model,
            "base_url": self.base_url,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "mode": self.mode,
            "proxy_port": self.proxy_port,
        }

    def update_from_dict(self, data: dict):
        """Update fields from a dict (used by settings API). Re-applies mode."""
        for key in ("provider", "api_key", "model", "base_url",
                     "max_tokens", "temperature", "mode", "proxy_port"):
            if key in data and data[key] is not None:
                val = data[key]
                if key in ("max_tokens", "temperature", "proxy_port"):
                    val = type(getattr(self, key))(val)  # cast numeric types
                setattr(self, key, val)
        self._apply_mode()


class EmbeddingConfig(BaseSettings):
    provider: str = "openai"
    model: str = "text-embedding-3-small"
    api_key: str = ""
    base_url: Optional[str] = None

    model_config = {"env_prefix": "EMBEDDING_"}


# ============================================================
# Network Resilience Configuration
# ============================================================

class ResilienceConfig:
    """
    Central configuration for all network-resilience behaviour.
    All timeouts are in seconds; all retry counts are integers.

    DESIGN RULE: tool-call timeouts must be SHORT (≤15s).
    A tool that hasn't responded in 15s has a broken connection, not a slow one.
    Retrying a broken connection won't fix it — fail fast and let the user retry.
    """

    # ── MCP Client ────────────────────────────────────────────
    mcp_call_timeout: float = 15.0         # max seconds for a single tool call (was 120s)
    mcp_connect_timeout: float = 5.0       # max seconds for MCP server handshake (was 10s)
    mcp_retry_max: int = 1                 # max retries on transient failures (was 3)
    mcp_retry_base_delay: float = 0.5      # base delay for exponential backoff (was 1.0s)
    mcp_retry_max_delay: float = 3.0       # cap on retry delay (was 15.0s)
    mcp_health_check_interval: float = 30.0  # seconds between connection health checks
    mcp_tool_cache_ttl: float = 300.0      # 5 min — tool list cache lifetime

    # ── LLM Client ────────────────────────────────────────────
    llm_request_timeout: float = 300.0     # max seconds for a full LLM request
    llm_connect_timeout: float = 30.0      # max seconds for TCP/TLS handshake
    llm_retry_max: int = 3                 # retries (only on transient errors)
    llm_retry_base_delay: float = 2.0      # base delay for LLM retry backoff
    llm_circuit_breaker_threshold: int = 5  # consecutive failures to open circuit
    llm_circuit_breaker_recovery: float = 60.0  # seconds before half-open trial

    # ── Agent Execution ───────────────────────────────────────
    agent_execution_timeout: float = 600.0  # max seconds for one agent.run()
    agent_tool_round_timeout: float = 120.0  # max seconds for one tool-calling round

    # ── HTTP Client (aiohttp / httpx) ─────────────────────────
    http_pool_max_connections: int = 4
    http_pool_max_keepalive: int = 2
    http_keepalive_timeout: float = 30.0

    # ── ChromaDB ──────────────────────────────────────────────
    chroma_search_timeout: float = 30.0    # max seconds for a vector search

    @classmethod
    def from_env(cls) -> "ResilienceConfig":
        """Override any field via RESILIENCE_<FIELD> env var."""
        inst = cls()
        import os
        for field_name in cls.__annotations__:
            env_key = f"RESILIENCE_{field_name.upper()}"
            env_val = os.getenv(env_key)
            if env_val is not None:
                typ = cls.__annotations__[field_name]
                try:
                    setattr(inst, field_name, typ(env_val))
                except (ValueError, TypeError):
                    pass
        return inst


# Global resilience config
resilience = ResilienceConfig.from_env()


class AppConfig:
    """Global application configuration."""

    def __init__(self):
        self.data_dir = Path(os.getenv("AI_EE_DATA_DIR", self._default_data_dir()))
        self.data_dir.mkdir(parents=True, exist_ok=True)

        self.db_path = self.data_dir / "ai_ee_copilot.db"
        self.uploads_dir = self.data_dir / "uploads"
        self.knowledge_dir = self.data_dir / "knowledge_base"
        self.chroma_dir = self.data_dir / "chroma_db"
        self.config_file = self.data_dir / "config.json"

        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        self.knowledge_dir.mkdir(parents=True, exist_ok=True)
        self.chroma_dir.mkdir(parents=True, exist_ok=True)

        self.llm = LLMConfig()
        self.embedding = EmbeddingConfig()

        self._load_config()

    @staticmethod
    def _default_data_dir() -> str:
        if os.name == "nt":
            base = os.getenv("APPDATA", os.path.expanduser("~"))
            return str(Path(base) / "ai-ee-copilot")
        return str(Path.home() / ".ai-ee-copilot")

    def _load_config(self):
        """Load config from JSON file. Env vars always take priority."""
        if self.config_file.exists():
            try:
                with open(self.config_file, "r", encoding="utf-8") as f:
                    data = json.load(f)

                llm_data = data.get("llm", {})
                emb_data = data.get("embedding", {})

                llm_clean = {k: v for k, v in llm_data.items()
                            if v is not None and v != ""}
                emb_clean = {k: v for k, v in emb_data.items()
                            if v is not None and v != ""}

                self.llm.update_from_dict(llm_clean)
                self.embedding = EmbeddingConfig(**emb_clean)
            except Exception as e:
                print(f"Warning: Failed to load config: {e}")

    def save_config(self):
        """Save current config to JSON file."""
        data = {
            "llm": self.llm.to_dict(),
            "embedding": {
                "provider": self.embedding.provider,
                "model": self.embedding.model,
                "api_key": self.embedding.api_key,
                "base_url": self.embedding.base_url,
            },
        }
        with open(self.config_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)


# Global config instance
config = AppConfig()
