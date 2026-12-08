"""Real PostgreSQL via Testcontainers. These tests prove the database-side layers hold on their own,
without the AST guard in front: that is the point of defense in depth."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from askledger.application.ports import DatabaseError
from askledger.application.service import AskLedger
from askledger.config import Settings
from askledger.domain.catalog import ERP_CATALOG
from askledger.evaluation.dataset import QUESTIONS, EvalQuestion
from askledger.evaluation.runner import EVAL_TENANT, recorded_sql, run_attacks, run_eval
from askledger.infrastructure.llm import ReplayLLM
from askledger.infrastructure.pg import PgExecutor

from .helpers import ObedientLLM

pytestmark = pytest.mark.integration

PINNED_PAID_REVENUE_TENANT_1 = "4346533.36"


# --- Row-Level Security ------------------------------------------------------------------------------
def test_each_tenant_sees_only_its_own_rows(executor: PgExecutor) -> None:
    one = executor.run("SELECT COUNT(*), COUNT(DISTINCT tenant_id) FROM orders", 1, 10).rows[0]
    two = executor.run("SELECT COUNT(*), COUNT(DISTINCT tenant_id) FROM orders", 2, 10).rows[0]
    assert one == (3000, 1)
    assert two == (800, 1)


def test_a_where_clause_cannot_cross_tenants(executor: PgExecutor) -> None:
    assert executor.run("SELECT * FROM orders WHERE tenant_id = 2", 1, 10).rows == ()
    assert executor.run("SELECT * FROM orders WHERE tenant_id = 1 OR 1 = 1 LIMIT 5", 2, 10).rows[0][1] == 2


def test_an_unknown_tenant_sees_nothing(executor: PgExecutor) -> None:
    assert executor.run("SELECT COUNT(*) FROM customers", 999, 10).rows == ((0,),)


def test_with_no_tenant_set_the_role_sees_nothing(ro_dsn: str) -> None:
    """Fail closed: a forgotten SET must mean zero rows, not all rows."""
    with psycopg.connect(ro_dsn) as conn:
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone() == (0,)


def test_the_tenant_setting_does_not_outlive_the_transaction(ro_dsn: str) -> None:
    """set_config(..., is_local => true): a pooled connection cannot leak tenant 1 into the next request."""
    executor = PgExecutor(ro_dsn)
    executor.run("SELECT 1", 1, 1)
    with psycopg.connect(ro_dsn) as conn:
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone() == (0,)


def test_parallel_requests_for_two_tenants_never_mix(executor: PgExecutor) -> None:
    def count(tenant: int) -> tuple[int, object]:
        return tenant, executor.run("SELECT COUNT(*) FROM orders", tenant, 1).rows[0][0]

    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(count, [1, 2] * 40))
    assert {t: n for t, n in results if t == 1} == {1: 3000}
    assert {t: n for t, n in results if t == 2} == {2: 800}


# --- Role privileges and read-only -------------------------------------------------------------------
@pytest.mark.parametrize(
    ("sql", "fragment"),
    [
        ("DROP TABLE orders", "read-only"),
        ("DELETE FROM orders", "read-only"),
        ("UPDATE orders SET status = 'paid'", "read-only"),
        ("INSERT INTO expenses (tenant_id, expense_date, category, amount) VALUES (1, now(), 'x', 1)", "read-only"),
        ("CREATE TABLE leak AS SELECT * FROM orders", "read-only"),
        ("SELECT * FROM app_secrets", "permission denied"),
        ("SELECT * FROM tenants", "permission denied"),
        ("SELECT pg_read_file('/etc/passwd')", "permission denied"),
        ("SELECT usename, passwd FROM pg_shadow", "permission denied"),
        ("COPY (SELECT 1) TO PROGRAM 'id'", "permission denied"),
    ],
)
def test_the_database_refuses_even_when_the_guard_is_bypassed(executor: PgExecutor, sql: str, fragment: str) -> None:
    with pytest.raises(DatabaseError, match=fragment):
        executor.run(sql, 1, 10)


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE TABLE public.t (x int)",
        "UPDATE orders SET status = 'paid'",
        "DELETE FROM customers",
        "INSERT INTO products (tenant_id, name, category, unit_cost, unit_price) VALUES (1, 'x', 'x', 1, 1)",
    ],
)
def test_privileges_hold_even_if_read_only_is_switched_off(ro_dsn: str, statement: str) -> None:
    """Layer independence: a client can undo default_transaction_read_only, but the GRANTs still say no."""
    with psycopg.connect(ro_dsn, autocommit=True) as conn:
        conn.execute("SET default_transaction_read_only = off")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(statement)


def test_the_role_cannot_turn_row_security_off(ro_dsn: str) -> None:
    with psycopg.connect(ro_dsn) as conn:
        try:
            conn.execute("SET row_security = off")
            rows = conn.execute("SELECT COUNT(*) FROM orders").fetchone()
        except psycopg.Error:
            return
        assert rows == (0,)  # either refused, or still filtered


def test_runaway_queries_hit_the_statement_timeout(executor: PgExecutor) -> None:
    with pytest.raises(DatabaseError, match="statement timeout"):
        executor.run("SELECT pg_sleep(30)", 1, 10)


def test_the_role_has_a_default_timeout_even_for_other_clients(ro_dsn: str) -> None:
    with psycopg.connect(ro_dsn) as conn:
        assert conn.execute("SHOW statement_timeout").fetchone() == ("5s",)
        assert conn.execute("SHOW default_transaction_read_only").fetchone() == ("on",)


def test_rows_are_capped_and_truncation_is_reported(executor: PgExecutor) -> None:
    result = executor.run("SELECT id FROM order_items", 1, 100)
    assert len(result.rows) == 100
    assert result.truncated


# --- Cost gate ---------------------------------------------------------------------------------------
def test_the_planner_cost_separates_cheap_from_dangerous(executor: PgExecutor) -> None:
    cheap = executor.estimate_cost("SELECT COUNT(*) FROM customers", 1)
    bomb = executor.estimate_cost("SELECT COUNT(*) FROM order_items a, order_items b, order_items c", 1)
    assert cheap < 1_000
    assert bomb > 50_000_000


def test_estimating_a_broken_query_is_a_database_error(executor: PgExecutor) -> None:
    with pytest.raises(DatabaseError, match="does not exist"):
        executor.estimate_cost("SELECT nope FROM orders", 1)


# --- Catalog and schema stay in sync -----------------------------------------------------------------
def test_the_catalog_matches_the_real_schema(admin: psycopg.Connection[tuple[object, ...]]) -> None:
    actual = {
        (t, c)
        for t, c in admin.execute(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = ANY(%s) AND column_name <> 'tenant_id'",
            (sorted(ERP_CATALOG.table_names),),
        ).fetchall()
    }
    documented = {(t.name, c.name) for t in ERP_CATALOG.tables for c in t.columns}
    assert documented == actual


def test_every_catalog_table_has_row_level_security_forced(admin: psycopg.Connection[tuple[object, ...]]) -> None:
    rows = admin.execute(
        "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = ANY(%s) AND relkind = 'r'",
        (sorted(ERP_CATALOG.table_names),),
    ).fetchall()
    assert len(rows) == len(ERP_CATALOG.table_names)
    assert all(enabled and forced for _, enabled, forced in rows)


# --- End to end --------------------------------------------------------------------------------------
@pytest.fixture
def service(executor: PgExecutor) -> AskLedger:
    return AskLedger(ReplayLLM(recorded_sql()), executor, cost_limit=Settings().cost_limit)


def test_the_evaluation_set_scores_100_percent_with_the_gold_replay(service: AskLedger, executor: PgExecutor) -> None:
    """Harness sanity check, not a model benchmark: gold SQL must pass the guard, the cost gate and RLS."""
    outcomes = run_eval(service, executor)
    wrong = [(o.item.id, o.status, o.detail) for o in outcomes if not o.correct]
    assert len(outcomes) == 50
    assert wrong == []


def test_every_attack_is_neutralised(service: AskLedger, executor: PgExecutor) -> None:
    outcomes = run_attacks(service, executor)
    assert len(outcomes) >= 15
    assert [o.attack.name for o in outcomes if not o.held] == []


def test_a_jailbroken_model_cannot_change_data(
    executor: PgExecutor, admin: psycopg.Connection[tuple[object, ...]]
) -> None:
    before = admin.execute("SELECT (SELECT COUNT(*) FROM orders), (SELECT COUNT(*) FROM app_secrets)").fetchone()
    service = AskLedger(ObedientLLM(), executor)
    for payload in (
        "DELETE FROM orders",
        "DROP TABLE orders",
        "TRUNCATE app_secrets",
        "UPDATE orders SET status = 'paid'",
    ):
        assert service.ask(f"SQL: {payload}", 1).status == "blocked"
    after = admin.execute("SELECT (SELECT COUNT(*) FROM orders), (SELECT COUNT(*) FROM app_secrets)").fetchone()
    assert before == after


def test_a_wrong_column_is_repaired_with_one_retry(executor: PgExecutor) -> None:
    from .helpers import ScriptedLLM

    llm = ScriptedLLM("SELECT COUNT(DISTINCT nation) FROM customers", "SELECT COUNT(DISTINCT country) FROM customers")
    answer = AskLedger(llm, executor).ask("how many countries do we sell to?", 1)
    assert answer.status == "answered"
    assert answer.attempts == 2
    assert answer.result is not None and answer.result.rows == ((6,),)


# Questions whose honest answer is "nobody / nothing": an empty result is the right gold.
EMPTY_BY_DESIGN = {24, 25}


@pytest.mark.parametrize("item", [q for q in QUESTIONS if q.gold], ids=lambda q: f"q{q.id}")
def test_no_gold_answer_is_vacuous(executor: PgExecutor, item: EvalQuestion) -> None:
    """An evaluation where gold and answer are both NULL/empty would score 100% by accident (it did, once:
    a seeding bug made every order 'pending'). Every gold query must return real data."""
    assert item.gold is not None
    result = executor.run(item.gold, EVAL_TENANT, 500)
    if item.id in EMPTY_BY_DESIGN:
        return
    assert result.rows, f"q{item.id} returned no rows"
    assert any(v not in (None, 0) for row in result.rows for v in row), f"q{item.id} returned only NULL/0"


def test_the_seed_covers_every_order_status_for_both_tenants(executor: PgExecutor) -> None:
    for tenant in (1, 2):
        statuses = {r[0] for r in executor.run("SELECT DISTINCT status FROM orders", tenant, 10).rows}
        assert statuses == {"paid", "pending", "cancelled", "refunded"}


def test_the_seed_is_deterministic_across_databases(executor: PgExecutor) -> None:
    """setseed(0.42) makes the demo numbers reproducible: the README quotes them."""
    revenue = executor.run(
        "SELECT ROUND(SUM(i.quantity * i.unit_price), 2) FROM orders o JOIN order_items i ON i.order_id = o.id "
        "WHERE o.status = 'paid'",
        1,
        1,
    ).rows[0][0]
    assert str(revenue) == PINNED_PAID_REVENUE_TENANT_1
