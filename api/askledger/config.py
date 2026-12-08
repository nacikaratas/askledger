from __future__ import annotations

from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed, validated environment; the process fails fast on a bad value."""

    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    # The application connects as the least-privilege role, never as the owner.
    database_url: str = "postgresql://askledger_ro:askledger_ro@localhost:5432/erp"
    statement_timeout_ms: int = Field(default=5_000, ge=100, le=60_000)
    max_rows: int = Field(default=500, ge=1, le=10_000)
    cost_limit: float = Field(default=50_000.0, gt=0)
    cors_origins: str = "http://localhost:3001"
    # "replay": offline, answers only the recorded demo questions (no key needed).
    # "openai": any OpenAI-compatible endpoint (Gemini, Groq, Ollama).
    llm_provider: Literal["replay", "openai"] = "replay"
    llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    llm_api_key: SecretStr = SecretStr("")
    llm_model: str = "gemini-2.0-flash"
    llm_timeout_seconds: float = Field(default=30.0, gt=0)
