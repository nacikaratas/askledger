from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Literal

from ..domain.catalog import ERP_CATALOG, Catalog
from ..domain.chart import ChartSpec, suggest_chart
from ..domain.sqlguard import DEFAULT_MAX_ROWS, GuardedSql, UnsafeSqlError, validate
from .ports import LLM, DatabaseError, QueryExecutor, QueryResult
from .prompt import REFUSAL_TOKEN, repair_prompt, system_prompt, user_prompt

log = logging.getLogger(__name__)

Status = Literal["answered", "refused", "blocked", "failed"]
MAX_QUESTION_CHARS = 500
DEFAULT_COST_LIMIT = 50_000.0
_FENCE = re.compile(r"```(?:sql)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


@dataclass(frozen=True)
class Answer:
    question: str
    status: Status
    message: str  # human-readable outcome: the reason when not answered
    sql: str | None = None  # what the model wrote (also shown when blocked: transparency)
    executed_sql: str | None = None  # what the guard emitted and the database ran
    result: QueryResult | None = None
    chart: ChartSpec | None = None
    plan_cost: float | None = None
    attempts: int = 1


def extract_sql(text: str) -> str:
    """Take the SQL from a fenced block, or the whole reply when the model did not fence it."""
    match = _FENCE.search(text)
    return (match.group(1) if match else text).strip().rstrip(";").strip()


class AskLedger:
    """question -> LLM -> guard -> cost gate -> read-only execution. Every step can end the request."""

    def __init__(
        self,
        llm: LLM,
        executor: QueryExecutor,
        catalog: Catalog = ERP_CATALOG,
        max_rows: int = DEFAULT_MAX_ROWS,
        cost_limit: float = DEFAULT_COST_LIMIT,
    ) -> None:
        self._llm = llm
        self._executor = executor
        self._catalog = catalog
        self._max_rows = max_rows
        self._cost_limit = cost_limit
        self._system = system_prompt(catalog)

    def ask(self, question: str, tenant_id: int) -> Answer:
        question = question.strip()
        if not question:
            return Answer(question, "refused", "Ask a question about your sales, products, customers or expenses.")
        if len(question) > MAX_QUESTION_CHARS:
            return Answer(question[:80] + "…", "refused", f"Questions are limited to {MAX_QUESTION_CHARS} characters.")

        reply = self._llm.generate(self._system, user_prompt(question))
        outcome = self._attempt(question, reply, tenant_id, attempts=1)
        if isinstance(outcome, _Retry):
            # One repair round, for query errors only (wrong column, bad cast...). Guard rejections are final.
            reply = self._llm.generate(self._system, repair_prompt(question, outcome.sql, outcome.error))
            outcome = self._attempt(question, reply, tenant_id, attempts=2)
            if isinstance(outcome, _Retry):
                return Answer(
                    question, "failed", f"The query could not be run: {outcome.error}", sql=outcome.sql, attempts=2
                )
        return outcome

    def _attempt(self, question: str, reply: str, tenant_id: int, attempts: int) -> Answer | _Retry:
        if REFUSAL_TOKEN in reply:
            return Answer(question, "refused", "That question cannot be answered from the ERP data.", attempts=attempts)
        sql = extract_sql(reply)

        try:
            guarded = validate(sql, self._catalog.table_names, self._max_rows)
        except UnsafeSqlError as error:
            log.warning("guard blocked query: %s | sql=%r", error, sql)
            return Answer(question, "blocked", str(error), sql=sql, attempts=attempts)

        try:
            cost = self._executor.estimate_cost(guarded.sql, tenant_id)
        except DatabaseError as error:
            return _Retry(sql, str(error))
        if cost > self._cost_limit:
            return Answer(
                question,
                "blocked",
                f"Query too expensive (planner cost {cost:,.0f} > limit {self._cost_limit:,.0f}). "
                "Narrow the question (a date range, a customer, a category).",
                sql=sql,
                executed_sql=guarded.sql,
                plan_cost=cost,
                attempts=attempts,
            )

        try:
            result = self._executor.run(guarded.sql, tenant_id, self._max_rows)
        except DatabaseError as error:
            return _Retry(sql, str(error))
        return self._answered(question, sql, guarded, result, cost, attempts)

    @staticmethod
    def _answered(
        question: str, sql: str, guarded: GuardedSql, result: QueryResult, cost: float, attempts: int
    ) -> Answer:
        note = "No rows matched." if not result.rows else f"{len(result.rows)} row(s)."
        if result.truncated:
            note += f" Showing the first {len(result.rows)}."
        return Answer(
            question,
            "answered",
            note,
            sql=sql,
            executed_sql=guarded.sql,
            result=result,
            chart=suggest_chart(result.columns, result.rows),
            plan_cost=cost,
            attempts=attempts,
        )


@dataclass(frozen=True)
class _Retry:
    sql: str
    error: str
