from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from testcontainers.postgres import PostgresContainer

from askledger.infrastructure.pg import PgExecutor

# Ryuk (the reaper sidecar) cannot publish its port on some Docker Desktop setups; the fixture stops its own
# container, so the reaper is optional.
os.environ.setdefault("TESTCONTAINERS_RYUK_DISABLED", "true")

INIT_SQL = Path(__file__).resolve().parents[2] / "db" / "init.sql"


@pytest.fixture(scope="session")
def admin_dsn() -> Iterator[str]:
    """A real PostgreSQL 16 initialised with the exact script the docker image runs on first start."""
    with PostgresContainer("postgres:16-alpine", username="postgres", password="postgres", dbname="erp") as pg:
        dsn = pg.get_connection_url().replace("postgresql+psycopg2://", "postgresql://")
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute(INIT_SQL.read_text(encoding="utf-8"))
        yield dsn


@pytest.fixture(scope="session")
def ro_dsn(admin_dsn: str) -> str:
    """The same database, as the least-privilege role the application uses."""
    return admin_dsn.replace("postgres:postgres@", "askledger_ro:askledger_ro@")


@pytest.fixture
def executor(ro_dsn: str) -> PgExecutor:
    return PgExecutor(ro_dsn, statement_timeout_ms=1_500)


@pytest.fixture
def admin(admin_dsn: str) -> Iterator[psycopg.Connection[tuple[object, ...]]]:
    conn = psycopg.connect(admin_dsn, autocommit=True)
    yield conn
    conn.close()
