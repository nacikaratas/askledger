from __future__ import annotations

import datetime as dt
from decimal import Decimal

from askledger.domain.chart import suggest_chart


def test_no_rows_is_a_table() -> None:
    assert suggest_chart(["a"], []).kind == "table"


def test_single_number_is_a_metric() -> None:
    spec = suggest_chart(["revenue"], [(Decimal("12.5"),)])
    assert (spec.kind, spec.y) == ("metric", "revenue")


def test_category_and_number_is_a_bar_chart() -> None:
    spec = suggest_chart(["country", "n"], [("TR", 3), ("DE", 2)])
    assert (spec.kind, spec.x, spec.y) == ("bar", "country", "n")


def test_date_and_number_is_a_line_chart() -> None:
    spec = suggest_chart(["month", "revenue"], [(dt.date(2025, 1, 1), Decimal(1)), (dt.date(2025, 2, 1), Decimal(2))])
    assert (spec.kind, spec.x) == ("line", "month")


def test_too_many_categories_fall_back_to_a_table() -> None:
    rows = [(f"c{i}", i) for i in range(100)]
    assert suggest_chart(["name", "n"], rows).kind == "table"


def test_text_only_is_a_table() -> None:
    assert suggest_chart(["name"], [("a",), ("b",)]).kind == "table"


def test_booleans_are_not_numbers() -> None:
    assert suggest_chart(["a", "b"], [("x", True), ("y", False)]).kind == "table"


def test_last_numeric_column_is_the_value() -> None:
    spec = suggest_chart(["name", "rank", "revenue"], [("a", 1, 10.0), ("b", 2, 5.0)])
    assert spec.y == "revenue"
