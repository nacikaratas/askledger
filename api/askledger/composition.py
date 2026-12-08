from __future__ import annotations

from .application.ports import LLM
from .application.service import AskLedger
from .config import Settings
from .evaluation.runner import recorded_sql
from .infrastructure.llm import OpenAICompatibleLLM, ReplayLLM
from .infrastructure.pg import PgExecutor


def build_llm(settings: Settings, provider: str | None = None) -> LLM:
    if (provider or settings.llm_provider) == "openai":
        return OpenAICompatibleLLM(
            settings.llm_base_url,
            settings.llm_api_key.get_secret_value(),
            settings.llm_model,
            settings.llm_timeout_seconds,
        )
    return ReplayLLM(recorded_sql())


def build_executor(settings: Settings) -> PgExecutor:
    return PgExecutor(settings.database_url, settings.statement_timeout_ms)


def build_service(settings: Settings, provider: str | None = None) -> AskLedger:
    """The composition root: the only place where ports are wired to adapters."""
    return AskLedger(
        build_llm(settings, provider),
        build_executor(settings),
        max_rows=settings.max_rows,
        cost_limit=settings.cost_limit,
    )
