# Database design

PostgreSQL 16. Everything below is created by [`db/init.sql`](../db/init.sql), which runs on the first start of the
`db` container and, unchanged, in the integration tests.

## ER diagram

```mermaid
erDiagram
    tenants   ||--o{ customers   : owns
    tenants   ||--o{ products    : owns
    tenants   ||--o{ orders      : owns
    tenants   ||--o{ order_items : owns
    tenants   ||--o{ expenses    : owns
    customers ||--o{ orders      : places
    orders    ||--|{ order_items : contains
    products  ||--o{ order_items : "sold as"

    tenants { int id PK  text name }
    customers { int id PK  int tenant_id FK  text name  char2 country  text segment  date created_at }
    products { int id PK  int tenant_id FK  text name  text category  numeric unit_cost  numeric unit_price }
    orders { int id PK  int tenant_id FK  int customer_id FK  date order_date  text status }
    order_items { int id PK  int tenant_id FK  int order_id FK  int product_id FK  int quantity  numeric unit_price  numeric unit_cost }
    expenses { int id PK  int tenant_id FK  date expense_date  text category  numeric amount }
    app_secrets { int id PK  text name  text value }
```

`app_secrets` is deliberately outside the catalog and outside every grant. It exists to prove that a question can
never reach it (guard: table allow-list; database: `permission denied`).

## What the schema enforces (not just the application)

| Rule | Mechanism |
|---|---|
| Money has no float error | `numeric(12,2)` for prices, costs and amounts |
| Enumerations | `CHECK (segment IN (...))`, `CHECK (status IN (...))` |
| Positive quantities and amounts | `CHECK (quantity > 0)`, `CHECK (amount > 0)`, `CHECK (unit_cost >= 0)` |
| Referential integrity | foreign keys from every table to `tenants`, `orders → customers`, `order_items → orders/products` |
| Tenant isolation | `ENABLE` **and** `FORCE ROW LEVEL SECURITY` on the five ERP tables, policy `tenant_isolation` |
| Least privilege | role `askledger_ro`: `SELECT` on five tables only; `NOSUPERUSER NOBYPASSRLS`; `CONNECTION LIMIT 20` |
| Safe defaults for any client | role settings: `default_transaction_read_only = on`, `statement_timeout = '5s'`, `idle_in_transaction_session_timeout = '10s'` |

### Row-Level Security

```sql
CREATE POLICY tenant_isolation ON orders
  USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::int);
```

- The application sets `app.tenant_id` with `set_config(..., is_local => true)` at the start of each transaction, so
  the value dies with the transaction and a pooled connection cannot leak it into the next request.
- `current_setting(..., true)` returns `NULL` when the setting does not exist and `NULLIF(..., '')` covers the
  empty string left behind after a `SET LOCAL` ends: both compare as `NULL`, so **no tenant set means zero rows**
  (fail closed). Tests: `test_with_no_tenant_set_the_role_sees_nothing`,
  `test_the_tenant_setting_does_not_outlive_the_transaction`.
- `FORCE` makes the policy apply to the table owner too, so a future change that runs the app as the owner would
  still be filtered.

## Indexes and why

| Index | Serves |
|---|---|
| `orders (tenant_id, order_date)` | date-range questions ("Q1 2026", "per month in 2025"): equality on the RLS column first, then the range |
| `orders (customer_id)` | joins from customers to their orders |
| `order_items (order_id)` | the join every revenue/profit question makes |
| `order_items (product_id)` | per-product and per-category questions |
| `customers (tenant_id)`, `products (tenant_id)` | the RLS predicate itself |
| `expenses (tenant_id, expense_date)` | monthly expense reports |

At the demo size (a few thousand rows) the planner correctly prefers sequential scans, as the plans below show. The
indexes are there for the shape the schema would have at real volume, where the leading `tenant_id` column lets
Row-Level Security turn into an index condition instead of a filter.

## EXPLAIN ANALYZE examples

Both are run as `askledger_ro` with `app.tenant_id = 1` (full text in [`explain-queries.txt`](explain-queries.txt)).

### 1. "Top 5 customers by revenue": 7 ms

```
Limit  (cost=529.64..529.65 rows=5) (actual rows=5 loops=1)
  ->  Sort  Sort Key: sum(quantity * unit_price) DESC, c.name   Sort Method: top-N heapsort  Memory: 25kB
        ->  HashAggregate  Group Key: c.id   (actual rows=200)
              ->  Hash Join  Hash Cond: (o.customer_id = c.id)   (actual rows=5974)
                    ->  Hash Join  Hash Cond: (i.order_id = o.id)
                          ->  Seq Scan on order_items i
                                Filter: (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::integer)
                                Rows Removed by Filter: 2000
                          ->  Hash
                                ->  Seq Scan on orders o   Filter: status = 'paid' AND tenant_id = ...
                                      Rows Removed by Filter: 1411
 Planning Time: 2.7 ms   Execution Time: 6.9 ms
```

Read it like this: the `tenant_id = NULLIF(current_setting(...))` filter on **every** table is Row-Level Security
being injected by the planner. The model never wrote it and could not remove it. `Rows Removed by Filter: 2000` on
`order_items` is tenant 2's rows, filtered before they can influence the result. Planner cost 529.6, far below the
cost gate (50 000).

### 2. The cartesian bomb: cost 6.3 billion, never executed

```
Aggregate  (cost=6328829043.75..6328829043.76 rows=1)
  ->  Nested Loop  (cost=0.00..5274141543.75 rows=421875000000)
```

`SELECT COUNT(*) FROM order_items a, order_items b, order_items c` is a perfectly legal SELECT over allowed tables;
the AST guard accepts it. `EXPLAIN` (which executes nothing) reports 421 billion rows, so the cost gate refuses it in
milliseconds. Without the gate the only protection would be the 5 s timeout, after burning 5 s of CPU per request.

## Seed data

Deterministic: `setseed(0.42)` makes `random()` reproducible, so the evaluation set has stable answers and the
numbers in the README are the numbers you will get. Tenant 1 (*Acme Trading*): 200 customers, 40 products,
3 000 orders, 7 500 order lines. Tenant 2 (*Globex Retail*): 60 / 20 / 800 / 2 000. Orders span 2025-01-01 to
2026-06-30.

> A bug worth remembering: the first seed used `LATERAL (SELECT random() AS p)`. An uncorrelated `LATERAL`
> subquery is evaluated **once**, so every order got the same status (`pending`) and every product the same cost.
> The evaluation then scored 100% on questions whose true answer was `NULL`, vacuously. Fixed by putting `random()`
> in a select list that depends on the generated row, and by `test_no_gold_answer_is_vacuous`, which fails if any
> gold query returns only NULL/0 or no rows.
