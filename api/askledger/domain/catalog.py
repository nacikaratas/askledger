"""The queryable surface of the ERP database.

One source of truth for two consumers: the prompt (what the model is told about the schema) and the
SQL guard (the table allow-list). A table that is not in this catalog cannot be queried, whatever
the model writes.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    description: str


@dataclass(frozen=True)
class Table:
    name: str
    description: str
    columns: tuple[Column, ...]


@dataclass(frozen=True)
class Catalog:
    tables: tuple[Table, ...]
    business_rules: tuple[str, ...]

    @property
    def table_names(self) -> frozenset[str]:
        return frozenset(t.name for t in self.tables)

    def render(self) -> str:
        """Schema text for the system prompt: DDL-like, with a description on every table and column."""
        lines: list[str] = []
        for table in self.tables:
            lines.append(f"-- {table.description}")
            lines.append(f"TABLE {table.name} (")
            lines.extend(f"  {c.name} {c.type},  -- {c.description}" for c in table.columns)
            lines.append(")")
            lines.append("")
        lines.append("Business rules:")
        lines.extend(f"- {rule}" for rule in self.business_rules)
        return "\n".join(lines)


ERP_CATALOG = Catalog(
    tables=(
        Table(
            "customers",
            "Companies that buy from us.",
            (
                Column("id", "integer", "primary key"),
                Column("name", "text", "company name"),
                Column("country", "char(2)", "ISO country code: TR, DE, US, GB, NL, FR"),
                Column("segment", "text", "retail | wholesale | enterprise"),
                Column("created_at", "date", "when the customer was onboarded"),
            ),
        ),
        Table(
            "products",
            "Items we sell.",
            (
                Column("id", "integer", "primary key"),
                Column("name", "text", "product name"),
                Column("category", "text", "Hardware | Software | Services | Supplies | Furniture"),
                Column("unit_cost", "numeric(12,2)", "what one unit costs us"),
                Column("unit_price", "numeric(12,2)", "list price of one unit"),
            ),
        ),
        Table(
            "orders",
            "Sales orders. One row per order; lines are in order_items.",
            (
                Column("id", "integer", "primary key"),
                Column("customer_id", "integer", "references customers.id"),
                Column("order_date", "date", "data covers 2025-01-01 to 2026-06-30"),
                Column("status", "text", "paid | pending | cancelled | refunded"),
            ),
        ),
        Table(
            "order_items",
            "Order lines. Revenue and profit are computed from here.",
            (
                Column("id", "integer", "primary key"),
                Column("order_id", "integer", "references orders.id"),
                Column("product_id", "integer", "references products.id"),
                Column("quantity", "integer", "units sold"),
                Column("unit_price", "numeric(12,2)", "price actually charged per unit (after discount)"),
                Column("unit_cost", "numeric(12,2)", "our cost per unit at the time of sale"),
            ),
        ),
        Table(
            "expenses",
            "Operating expenses booked per month (not tied to orders).",
            (
                Column("id", "integer", "primary key"),
                Column("expense_date", "date", "first day of the month the expense belongs to"),
                Column("category", "text", "Payroll | Rent | Marketing | Logistics"),
                Column("amount", "numeric(12,2)", "amount in the company currency"),
            ),
        ),
    ),
    business_rules=(
        "Revenue = SUM(order_items.quantity * order_items.unit_price) over orders with status = 'paid'.",
        "Gross profit = SUM(order_items.quantity * (order_items.unit_price - order_items.unit_cost)) over paid orders.",
        "Data is already restricted to the current company; never filter on a tenant column.",
        "A quarter is three calendar months (Q1 = Jan-Mar). Use explicit date ranges, never CURRENT_DATE.",
    ),
)
