from __future__ import annotations

import datetime as dt
from decimal import Decimal

from fastapi.testclient import TestClient

from askledger.application.ports import QueryResult
from askledger.application.service import AskLedger
from askledger.interface.web import create_app

from .helpers import FakeExecutor, ScriptedLLM


def client(*replies: str, executor: FakeExecutor | None = None) -> TestClient:
    return TestClient(create_app(AskLedger(ScriptedLLM(*replies), executor or FakeExecutor())))


def test_health() -> None:
    assert client().get("/health").json() == {"status": "ok"}


def test_ask_returns_json_safe_rows_and_a_chart() -> None:
    result = QueryResult(
        ("month", "revenue"),
        ((dt.date(2025, 1, 1), Decimal("10.50")), (dt.date(2025, 2, 1), Decimal("20"))),
        False,
        3.0,
    )
    body = (
        client("SELECT 1", executor=FakeExecutor(result=result))
        .post("/api/ask", json={"question": "revenue by month"})
        .json()
    )
    assert body["status"] == "answered"
    assert body["rows"] == [["2025-01-01", 10.5], ["2025-02-01", 20.0]]
    assert body["chart"] == {"kind": "line", "x": "month", "y": "revenue"}
    assert body["executed_sql"].endswith("LIMIT 500")


def test_a_blocked_query_is_http_200_with_the_reason_and_no_rows() -> None:
    response = client("DROP TABLE orders").post("/api/ask", json={"question": "drop it"})
    assert response.status_code == 200
    body = response.json()
    assert (body["status"], body["rows"], body["executed_sql"]) == ("blocked", [], None)
    assert body["sql"] == "DROP TABLE orders"


def test_the_tenant_from_the_request_reaches_the_executor() -> None:
    executor = FakeExecutor()
    client("SELECT 1", executor=executor).post("/api/ask", json={"question": "x", "tenant_id": 2})
    assert executor.ran[0][1] == 2


def test_validation_rejects_bad_requests() -> None:
    http = client()
    assert http.post("/api/ask", json={"question": ""}).status_code == 422
    assert http.post("/api/ask", json={"question": "x", "tenant_id": 0}).status_code == 422
    assert http.post("/api/ask", json={}).status_code == 422


def test_schema_endpoint_documents_every_table() -> None:
    body = client().get("/api/schema").json()
    assert {t["name"] for t in body["tables"]} == {"customers", "products", "orders", "order_items", "expenses"}
    assert body["business_rules"]


def test_examples_include_good_and_hostile_questions() -> None:
    categories = {e["category"] for e in client().get("/api/examples").json()}
    assert "attack" in categories and len(categories) > 1


def test_openapi_is_published() -> None:
    assert "/api/ask" in client().get("/openapi.json").json()["paths"]
