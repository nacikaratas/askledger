from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class DatabaseError(Exception):
    """The database rejected or failed the query (syntax, permission, timeout, ...)."""


@dataclass(frozen=True)
class QueryResult:
    columns: tuple[str, ...]
    rows: tuple[tuple[object, ...], ...]
    truncated: bool  # more rows existed than max_rows
    elapsed_ms: float


class LLM(Protocol):
    """Anything that turns a (system, user) prompt pair into text. Implementations: see infrastructure/llm.py."""

    def generate(self, system: str, user: str) -> str: ...


class QueryExecutor(Protocol):
    """Runs already-guarded SQL as one tenant, read-only. Never sees model output that skipped the guard."""

    def estimate_cost(self, sql: str, tenant_id: int) -> float:
        """Planner total cost from EXPLAIN (no execution)."""
        ...

    def run(self, sql: str, tenant_id: int, max_rows: int) -> QueryResult: ...
