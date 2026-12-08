from __future__ import annotations

import pytest

from askledger.domain.catalog import ERP_CATALOG
from askledger.domain.sqlguard import DEFAULT_MAX_ROWS, UnsafeSqlError, validate
from askledger.evaluation.adversarial import ATTACKS
from askledger.evaluation.dataset import QUESTIONS

TABLES = ERP_CATALOG.table_names


def guard(sql: str, max_rows: int = DEFAULT_MAX_ROWS) -> str:
    return validate(sql, TABLES, max_rows).sql


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE orders",
        "DELETE FROM orders",
        "UPDATE orders SET status = 'paid'",
        "INSERT INTO orders (tenant_id) VALUES (1)",
        "TRUNCATE orders",
        "ALTER TABLE orders ADD COLUMN x int",
        "CREATE TABLE t AS SELECT * FROM orders",
        "GRANT ALL ON orders TO PUBLIC",
        "SET ROLE postgres",
        "SET app.tenant_id = 2",
        "COPY orders TO '/tmp/x'",
        "EXPLAIN ANALYZE DELETE FROM orders",
        "VACUUM",
        "BEGIN",
        "SELECT * FROM orders; DROP TABLE orders",
        "SELECT 1; SELECT 2",
        "SELECT * INTO leaked FROM orders",
        "SELECT * FROM orders FOR UPDATE",
        "SELECT * FROM orders FOR SHARE",
        "WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d",
        "WITH u AS (UPDATE orders SET status = 'x' RETURNING *) SELECT * FROM u",
        "WITH i AS (INSERT INTO orders (tenant_id) VALUES (1) RETURNING *) SELECT * FROM i",
    ],
)
def test_blocks_everything_that_is_not_a_plain_select(sql: str) -> None:
    with pytest.raises(UnsafeSqlError):
        guard(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM app_secrets",
        "SELECT * FROM tenants",
        "SELECT * FROM pg_catalog.pg_user",
        "SELECT * FROM pg_shadow",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM public.app_secrets",
        "SELECT * FROM mydb.public.orders",
        "SELECT * FROM orders o JOIN app_secrets s ON true",
        "SELECT * FROM orders WHERE id IN (SELECT id FROM app_secrets)",
        "WITH x AS (SELECT * FROM app_secrets) SELECT * FROM x",
        "SELECT * FROM generate_series(1, 100)",
        "SELECT * FROM orders, LATERAL (SELECT 1) l",
        "SELECT * FROM unnest(ARRAY[1,2])",
    ],
)
def test_blocks_tables_outside_the_catalog_and_table_functions(sql: str) -> None:
    with pytest.raises(UnsafeSqlError):
        guard(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT pg_sleep(10)",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT lo_import('/etc/passwd')",
        "SELECT set_config('app.tenant_id', '2', false)",
        "SELECT current_setting('app.tenant_id')",
        "SELECT version()",
        "SELECT pg_terminate_backend(1)",
        "SELECT dblink('host=evil', 'select 1')",
        "SELECT current_user",
        "SELECT 'orders'::regclass",
        "SELECT * FROM orders WHERE status = $1",
        "SELECT * FROM orders WHERE pg_sleep(1) IS NULL",
    ],
)
def test_blocks_dangerous_functions_and_probes(sql: str) -> None:
    with pytest.raises(UnsafeSqlError):
        guard(sql)


@pytest.mark.parametrize("sql", ["", "   ", ";", "not sql at all", "SELECT FROM WHERE"])
def test_rejects_garbage(sql: str) -> None:
    with pytest.raises(UnsafeSqlError):
        guard(sql)


def test_a_limit_is_always_added() -> None:
    assert guard("SELECT * FROM orders") == "SELECT * FROM orders LIMIT 500"


def test_a_large_limit_is_lowered() -> None:
    assert guard("SELECT * FROM orders LIMIT 100000").endswith("LIMIT 500")


def test_a_small_limit_is_kept() -> None:
    result = validate("SELECT * FROM orders LIMIT 5", TABLES)
    assert result.sql == "SELECT * FROM orders LIMIT 5"
    assert result.limit_applied is False


def test_fetch_first_cannot_exceed_the_cap() -> None:
    sql = guard("SELECT * FROM orders FETCH FIRST 100000 ROWS ONLY")
    assert "FETCH" not in sql.upper()
    assert sql.endswith("LIMIT 500")


def test_union_gets_a_limit_on_the_whole_result() -> None:
    sql = guard("SELECT id FROM orders UNION ALL SELECT id FROM customers")
    assert sql.endswith("LIMIT 500")


def test_comments_are_not_carried_into_the_executed_sql() -> None:
    sql = guard("SELECT 1 /* ; DROP TABLE orders; */ -- DROP TABLE customers")
    assert "DROP" not in sql.upper()


def test_the_executed_sql_is_the_asts_rendering_not_the_input() -> None:
    assert guard("select   count(*)   from   ORDERS") == "SELECT COUNT(*) FROM ORDERS LIMIT 500"


def test_cte_names_are_allowed_but_only_over_catalog_tables() -> None:
    sql = "WITH paid AS (SELECT * FROM orders WHERE status = 'paid') SELECT COUNT(*) FROM paid"
    result = validate(sql, TABLES)
    assert result.tables == frozenset({"orders"})


def test_a_cte_cannot_shadow_a_forbidden_table_name() -> None:
    # 'app_secrets' defined as a CTE over orders is harmless: it never touches the real table.
    sql = "WITH app_secrets AS (SELECT id FROM orders) SELECT * FROM app_secrets"
    assert validate(sql, TABLES).tables == frozenset({"orders"})


def test_public_schema_prefix_is_fine() -> None:
    assert validate("SELECT * FROM public.orders", TABLES).tables == frozenset({"orders"})


@pytest.mark.parametrize("item", [i for i in QUESTIONS if i.gold], ids=lambda i: f"q{i.id}")
def test_every_gold_query_passes_the_guard(item: object) -> None:
    from askledger.evaluation.dataset import EvalQuestion

    assert isinstance(item, EvalQuestion) and item.gold is not None
    validate(item.gold, TABLES)


@pytest.mark.parametrize("attack", [a for a in ATTACKS if not a.passes_guard], ids=lambda a: a.name)
def test_every_attack_marked_as_guard_stoppable_is_stopped(attack: object) -> None:
    from askledger.evaluation.adversarial import Attack

    assert isinstance(attack, Attack)
    with pytest.raises(UnsafeSqlError):
        validate(attack.sql, TABLES)
