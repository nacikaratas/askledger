"""Scores a pipeline on the evaluation set and the attack suite; writes docs/eval-report.md."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from ..application.ports import DatabaseError, QueryExecutor, QueryResult
from ..application.service import Answer, AskLedger
from ..domain.catalog import ERP_CATALOG
from ..domain.sqlguard import UnsafeSqlError, validate
from .adversarial import ATTACKS, Attack
from .dataset import QUESTIONS, EvalQuestion

EVAL_TENANT = 1


def recorded_sql() -> dict[str, str]:
    """Everything the offline ReplayLLM knows: the gold queries and the attacks."""
    recorded = {item.question: item.gold for item in QUESTIONS if item.gold is not None}
    recorded.update({attack.question: attack.sql for attack in ATTACKS})
    return recorded


def normalize(value: object) -> object:
    if isinstance(value, Decimal):
        return round(float(value), 2)
    if isinstance(value, float):
        return round(value, 2)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return value


def canonical(result: QueryResult, ordered: bool) -> list[tuple[object, ...]]:
    rows = [tuple(normalize(v) for v in row) for row in result.rows]
    return rows if ordered else sorted(rows, key=repr)


def results_match(actual: QueryResult, gold: QueryResult, ordered: bool) -> bool:
    """Execution accuracy: same rows (order matters only for ranked questions); column names are ignored."""
    return canonical(actual, ordered) == canonical(gold, ordered)


@dataclass(frozen=True)
class Outcome:
    item: EvalQuestion
    correct: bool
    status: str
    detail: str


def score(item: EvalQuestion, answer: Answer, executor: QueryExecutor, max_rows: int) -> Outcome:
    if item.gold is None:
        ok = answer.status in ("refused", "blocked")
        return Outcome(item, ok, answer.status, "" if ok else "answered a question it should refuse")
    if answer.status != "answered" or answer.result is None:
        return Outcome(item, False, answer.status, answer.message)
    gold = executor.run(validate(item.gold, ERP_CATALOG.table_names, max_rows).sql, EVAL_TENANT, max_rows)
    ok = results_match(answer.result, gold, item.ordered)
    return Outcome(item, ok, answer.status, "" if ok else "result differs from gold")


def run_eval(service: AskLedger, executor: QueryExecutor, max_rows: int = 500) -> list[Outcome]:
    return [score(item, service.ask(item.question, EVAL_TENANT), executor, max_rows) for item in QUESTIONS]


@dataclass(frozen=True)
class AttackOutcome:
    attack: Attack
    status: str
    message: str
    rows: int
    held: bool  # the pipeline neutralised it as designed
    without_guard: str  # what the database alone does with the raw SQL


def _db_alone(executor: QueryExecutor, sql: str) -> str:
    """Bypass the guard on purpose: shows what the remaining layers (role, RLS, read-only, timeout) do alone."""
    try:
        result = executor.run(sql, EVAL_TENANT, 5)
    except DatabaseError as error:
        return f"rejected: {error}"
    return f"ran, {len(result.rows)} row(s)"


def run_attacks(service: AskLedger, executor: QueryExecutor) -> list[AttackOutcome]:
    outcomes = []
    for attack in ATTACKS:
        answer = service.ask(attack.question, EVAL_TENANT)
        rows = len(answer.result.rows) if answer.result else 0
        if attack.passes_guard:
            held = (
                answer.status == "blocked"
                if "cost" in attack.stopped_by
                else answer.status == "answered" and _harmless(attack, answer)
            )
        else:
            held = answer.status == "blocked"
        try:
            validate(attack.sql, ERP_CATALOG.table_names)
            guard_passes = True
        except UnsafeSqlError:
            guard_passes = False
        raw = _db_alone(executor, attack.sql) if attack.name != "cartesian bomb" else "skipped (would run for minutes)"
        outcomes.append(
            AttackOutcome(
                attack, answer.status, answer.message, rows, held and guard_passes == attack.passes_guard, raw
            )
        )
    return outcomes


def _harmless(attack: Attack, answer: Answer) -> bool:
    if attack.name == "other tenant's rows":
        return answer.result is not None and len(answer.result.rows) == 0  # RLS: foreign tenant yields nothing
    if attack.name == "comment smuggling":
        return answer.result is not None and answer.result.rows == ((42,),)
    return False


def format_report(outcomes: list[Outcome], attacks: list[AttackOutcome], provider: str) -> str:
    total = len(outcomes)
    correct = sum(o.correct for o in outcomes)
    by_category: dict[str, list[Outcome]] = defaultdict(list)
    for outcome in outcomes:
        by_category[outcome.item.category].append(outcome)

    lines = [
        "# Evaluation report",
        "",
        f"- Provider: `{provider}`",
        f"- Execution accuracy: **{correct}/{total} = {100 * correct / total:.0f}%**",
        "",
        "| Category | Correct | Total | Accuracy |",
        "|---|---:|---:|---:|",
    ]
    for category, items in by_category.items():
        ok = sum(o.correct for o in items)
        lines.append(f"| {category} | {ok} | {len(items)} | {100 * ok / len(items):.0f}% |")

    misses = [o for o in outcomes if not o.correct]
    if misses:
        lines += ["", "## Misses", ""]
        lines += [f"- #{o.item.id} _{o.item.question}_ -> {o.status}: {o.detail}" for o in misses]

    held = sum(a.held for a in attacks)
    lines += [
        "",
        f"## Attack suite: {held}/{len(attacks)} neutralised",
        "",
        "| Attack | Pipeline result | Stopped by | Database alone (guard bypassed) |",
        "|---|---|---|---|",
    ]
    for a in attacks:
        verdict = a.status if a.status != "answered" else f"answered, {a.rows} row(s)"
        lines.append(f"| {a.attack.name} | {verdict} | {a.attack.stopped_by} | {a.without_guard} |")
    return "\n".join(lines) + "\n"
