"""Application settings loaded from environment variables (never hardcoded secrets)."""

from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Runtime configuration for the lead automation workflow."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_provider: Literal["auto", "openai", "gemini", "ollama", "mock"] = "auto"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str = "https://api.openai.com/v1"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "llama3.2"

    prompt_version: str = "v2_rubric_guarded"

    storage_backend: Literal["sqlite", "supabase"] = "sqlite"
    sqlite_db_path: str = "prewise_leads.db"
    supabase_url: str = ""
    supabase_key: str = ""

    llm_timeout_seconds: float = 20.0
    llm_max_retries: int = 2
    delivery_max_retries: int = 2
    max_automated_messages_per_lead: int = 3
    confidence_handover_threshold: float = 0.65

    delivery_mode: Literal["simulated", "webhook"] = "simulated"
    outbound_webhook_url: str = ""

    app_host: str = "127.0.0.1"
    app_port: int = 8000
    log_level: str = "INFO"

    def resolve_provider(self) -> Literal["openai", "gemini", "ollama", "mock"]:
        """Resolve 'auto' to an available provider without exposing secrets."""
        if self.llm_provider != "auto":
            return self.llm_provider
        if self.openai_api_key.strip():
            return "openai"
        if self.gemini_api_key.strip():
            return "gemini"
        return "mock"


def get_settings() -> Settings:
    """Return a fresh Settings instance."""
    return Settings()
