"""Pick a sensible chart for a result set. Pure function, no I/O."""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

ChartKind = Literal["bar", "line", "metric", "table"]
MAX_BAR_CATEGORIES = 30


@dataclass(frozen=True)
class ChartSpec:
    kind: ChartKind
    x: str | None = None
    y: str | None = None


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)


def _is_temporal(value: object) -> bool:
    return isinstance(value, (dt.date, dt.datetime))


def suggest_chart(columns: Sequence[str], rows: Sequence[Sequence[object]]) -> ChartSpec:
    if not rows:
        return ChartSpec("table")
    first = rows[0]
    if len(rows) == 1 and len(columns) == 1 and _is_number(first[0]):
        return ChartSpec("metric", y=columns[0])

    numeric = [i for i, v in enumerate(first) if _is_number(v)]
    labels = [i for i, v in enumerate(first) if not _is_number(v) and v is not None]
    if not numeric or not labels or len(rows) < 2:
        return ChartSpec("table")

    label, value = labels[0], numeric[-1]
    if _is_temporal(first[label]):
        return ChartSpec("line", x=columns[label], y=columns[value])
    if len(rows) <= MAX_BAR_CATEGORIES:
        return ChartSpec("bar", x=columns[label], y=columns[value])
    return ChartSpec("table")
