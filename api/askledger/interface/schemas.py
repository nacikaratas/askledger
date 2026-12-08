from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from ..application.service import Answer


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2_000, examples=["Top 5 customers by revenue"])
    # Demo only: in production the tenant comes from the authenticated session, never from the request body.
    tenant_id: int = Field(default=1, ge=1, examples=[1])


class ChartOut(BaseModel):
    kind: Literal["bar", "line", "metric", "table"]
    x: str | None = None
    y: str | None = None


class AskResponse(BaseModel):
    question: str
    status: Literal["answered", "refused", "blocked", "failed"]
    message: str
    sql: str | None = None
    executed_sql: str | None = None
    columns: list[str] = []
    rows: list[list[object]] = []
    truncated: bool = False
    elapsed_ms: float | None = None
    plan_cost: float | None = None
    chart: ChartOut | None = None
    attempts: int = 1


def jsonable(value: object) -> object:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return value


def to_response(answer: Answer) -> AskResponse:
    result = answer.result
    return AskResponse(
        question=answer.question,
        status=answer.status,
        message=answer.message,
        sql=answer.sql,
        executed_sql=answer.executed_sql,
        columns=list(result.columns) if result else [],
        rows=[[jsonable(v) for v in row] for row in result.rows] if result else [],
        truncated=result.truncated if result else False,
        elapsed_ms=round(result.elapsed_ms, 1) if result else None,
        plan_cost=round(answer.plan_cost, 1) if answer.plan_cost is not None else None,
        chart=ChartOut(kind=answer.chart.kind, x=answer.chart.x, y=answer.chart.y) if answer.chart else None,
        attempts=answer.attempts,
    )


class ColumnOut(BaseModel):
    name: str
    type: str
    description: str


class TableOut(BaseModel):
    name: str
    description: str
    columns: list[ColumnOut]


class SchemaOut(BaseModel):
    tables: list[TableOut]
    business_rules: list[str]


class ExampleOut(BaseModel):
    category: str
    question: str
