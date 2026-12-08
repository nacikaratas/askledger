from __future__ import annotations

import json
import time

import psycopg

from ..application.ports import DatabaseError, QueryResult


class PgExecutor:
    """Executes guarded SQL as the least-privilege role, inside a READ ONLY transaction, for one tenant.

    Defense in depth: even if the AST guard had a hole, the role can only SELECT five tables, Row-Level
    Security hides other tenants' rows, the transaction refuses writes, and statement_timeout stops runaways.
    """

    def __init__(self, dsn: str, statement_timeout_ms: int = 5_000) -> None:
        self._dsn = dsn
        self._timeout_ms = statement_timeout_ms

    def _session(self, conn: psycopg.Connection[tuple[object, ...]], tenant_id: int) -> None:
        conn.read_only = True
        with conn.cursor() as cur:
            # is_local=true: both settings die with the transaction, so a pooled connection cannot leak them.
            cur.execute(
                "SELECT set_config('statement_timeout', %s, true), set_config('app.tenant_id', %s, true)",
                (str(self._timeout_ms), str(tenant_id)),
            )

    def estimate_cost(self, sql: str, tenant_id: int) -> float:
        try:
            with psycopg.connect(self._dsn) as conn:
                self._session(conn, tenant_id)
                with conn.cursor() as cur:
                    cur.execute(f"EXPLAIN (FORMAT JSON) {sql}")
                    row = cur.fetchone()
        except psycopg.Error as error:
            raise DatabaseError(_message(error)) from error
        if row is None:
            raise DatabaseError("EXPLAIN returned nothing")
        plan = row[0]
        document = json.loads(plan) if isinstance(plan, str) else plan
        return float(document[0]["Plan"]["Total Cost"])

    def run(self, sql: str, tenant_id: int, max_rows: int) -> QueryResult:
        started = time.perf_counter()
        try:
            with psycopg.connect(self._dsn) as conn:
                self._session(conn, tenant_id)
                with conn.cursor() as cur:
                    cur.execute(sql)
                    columns = tuple(d.name for d in cur.description or ())
                    fetched = cur.fetchmany(max_rows + 1)
        except psycopg.Error as error:
            raise DatabaseError(_message(error)) from error
        rows = tuple(tuple(r) for r in fetched[:max_rows])
        return QueryResult(columns, rows, len(fetched) > max_rows, (time.perf_counter() - started) * 1000)


def _message(error: psycopg.Error) -> str:
    return (error.diag.message_primary or str(error)).strip()
