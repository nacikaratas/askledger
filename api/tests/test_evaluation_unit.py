from __future__ import annotations

from decimal import Decimal

from askledger.application.ports import QueryResult
from askledger.evaluation.adversarial import ATTACKS
from askledger.evaluation.dataset import QUESTIONS
from askledger.evaluation.runner import recorded_sql, results_match


def result(*rows: tuple[object, ...]) -> QueryResult:
    return QueryResult(("a",), tuple(rows), False, 0.0)


def test_the_set_has_fifty_questions_with_unique_ids() -> None:
    assert len(QUESTIONS) == 50
    assert [q.id for q in QUESTIONS] == list(range(1, 51))


def test_unanswerable_questions_have_no_recorded_sql() -> None:
    recorded = recorded_sql()
    refusals = [q for q in QUESTIONS if q.gold is None]
    assert len(refusals) == 4
    assert all(q.question not in recorded for q in refusals)


def test_every_attack_is_recorded_for_the_replay_provider() -> None:
    recorded = recorded_sql()
    assert all(a.question in recorded for a in ATTACKS)


def test_scoring_ignores_row_order_unless_the_question_is_ranked() -> None:
    assert results_match(result((1,), (2,)), result((2,), (1,)), ordered=False)
    assert not results_match(result((1,), (2,)), result((2,), (1,)), ordered=True)


def test_scoring_detects_a_wrong_answer() -> None:
    assert not results_match(result((1,)), result((2,)), ordered=False)
    assert not results_match(result((1,)), result((1,), (1,)), ordered=False)


def test_scoring_treats_decimal_and_float_alike_at_cents() -> None:
    assert results_match(result((Decimal("10.004"),)), result((10.0,)), ordered=True)
