"""
Application configuration management.
"""
import os
import json
from pathlib import Path
from typing import Optional
from pydantic_settings import BaseSettings


class LLMConfig(BaseSettings):
    provider: str = "anthropic"
    api_key: str = ""
    model: str = "claude-sonnet-5"
    base_url: Optional[str] = None
    max_tokens: int = 8192
    temperature: float = 0.3
    # Fallback when cc switch proxy is unreachable
    fallback_base_url: Optional[str] = None
    fallback_api_key: str = ""
    fallback_model: str = ""

    model_config = {"env_prefix": "LLM_", "extra": "allow"}

    def __init__(self, **kwargs):
        # ---- Read cc switch settings.json ----
        claude_settings_path = Path.home() / ".claude" / "settings.json"
        cc_env = {}
        if claude_settings_path.exists():
            try:
                with open(claude_settings_path, "r", encoding="utf-8") as f:
                    cc_data = json.load(f)
                cc_env = cc_data.get("env", {})
            except Exception:
                pass

        # Merge cc switch env into os.environ for SDK compatibility
        for key in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL",
                     "ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL"):
            if key in cc_env and cc_env[key]:
                os.environ.setdefault(key, cc_env[key])

        env_api_key = (os.environ.get("ANTHROPIC_AUTH_TOKEN", "")
                       or os.environ.get("ANTHROPIC_API_KEY", ""))
        env_base_url = os.environ.get("ANTHROPIC_BASE_URL") or None
        env_model = (os.environ.get("ANTHROPIC_MODEL", "")
                     or os.environ.get("ANTHROPIC_DEFAULT_SONNET_MODEL", ""))

        super().__init__(**kwargs)

        if env_api_key and not self.api_key:
            self.api_key = env_api_key
        if env_base_url and not self.base_url:
            self.base_url = env_base_url
        if env_model and self.model == "claude-sonnet-5":
            self.model = env_model

        # ---- Auto-fallback for cc switch proxy ----
        # If cc switch proxy is unreachable, provide a direct DeepSeek fallback.
        # The user should configure fallback_* in settings UI.
        if self.base_url and "127.0.0.1" in str(self.base_url):
            print(f"[Config] cc switch proxy detected: {self.base_url}")
            if not self.fallback_base_url:
                # Default DeepSeek Anthropic-compatible endpoint
                self.fallback_base_url = "https://api.deepseek.com/anthropic"
                self.fallback_model = "deepseek-v4-pro"
                # Use same API key if not PROXY_MANAGED placeholder
                if self.api_key and "PROXY_MANAGED" not in self.api_key:
                    self.fallback_api_key = self.api_key
                print(f"[Config] Auto-fallback configured: {self.fallback_base_url}")


class EmbeddingConfig(BaseSettings):
    provider: str = "openai"
    model: str = "text-embedding-3-small"
    api_key: str = ""
    base_url: Optional[str] = None

    model_config = {"env_prefix": "EMBEDDING_"}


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
        """Load config from JSON file. Env vars always take priority over saved config."""
        if self.config_file.exists():
            try:
                with open(self.config_file, "r", encoding="utf-8") as f:
                    data = json.load(f)

                llm_data = data.get("llm", {})
                emb_data = data.get("embedding", {})

                # Merge: config.json provides defaults, but env vars override
                # Remove keys that are None/empty in the file to let __init__ use env vars
                llm_clean = {k: v for k, v in llm_data.items()
                            if v is not None and v != ""}
                emb_clean = {k: v for k, v in emb_data.items()
                            if v is not None and v != ""}

                self.llm = LLMConfig(**llm_clean)
                self.embedding = EmbeddingConfig(**emb_clean)
            except Exception as e:
                print(f"Warning: Failed to load config: {e}")

    def save_config(self):
        """Save current config to JSON file."""
        data = {
            "llm": {
                "provider": self.llm.provider,
                "api_key": self.llm.api_key,
                "model": self.llm.model,
                "base_url": self.llm.base_url,
                "max_tokens": self.llm.max_tokens,
                "temperature": self.llm.temperature,
            },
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
