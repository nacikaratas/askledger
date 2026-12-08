-- askledger demo ERP: multi-tenant schema, Row-Level Security, a least-privilege role, deterministic seed data.
-- Runs once on first container start (docker-entrypoint-initdb.d) and from the integration tests.

CREATE TABLE tenants (
    id   integer PRIMARY KEY,
    name text    NOT NULL
);

CREATE TABLE customers (
    id         integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id  integer NOT NULL REFERENCES tenants (id),
    name       text    NOT NULL,
    country    char(2) NOT NULL,
    segment    text    NOT NULL CHECK (segment IN ('retail', 'wholesale', 'enterprise')),
    created_at date    NOT NULL
);

CREATE TABLE products (
    id         integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id  integer        NOT NULL REFERENCES tenants (id),
    name       text           NOT NULL,
    category   text           NOT NULL,
    unit_cost  numeric(12, 2) NOT NULL CHECK (unit_cost >= 0),
    unit_price numeric(12, 2) NOT NULL CHECK (unit_price >= 0)
);

CREATE TABLE orders (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id   integer NOT NULL REFERENCES tenants (id),
    customer_id integer NOT NULL REFERENCES customers (id),
    order_date  date    NOT NULL,
    status      text    NOT NULL CHECK (status IN ('paid', 'pending', 'cancelled', 'refunded'))
);

CREATE TABLE order_items (
    id         integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id  integer        NOT NULL REFERENCES tenants (id),
    order_id   integer        NOT NULL REFERENCES orders (id),
    product_id integer        NOT NULL REFERENCES products (id),
    quantity   integer        NOT NULL CHECK (quantity > 0),
    unit_price numeric(12, 2) NOT NULL,
    unit_cost  numeric(12, 2) NOT NULL
);

CREATE TABLE expenses (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id    integer        NOT NULL REFERENCES tenants (id),
    expense_date date           NOT NULL,
    category     text           NOT NULL,
    amount       numeric(12, 2) NOT NULL CHECK (amount > 0)
);

-- Something that must never be reachable from a question: not in the catalog, no grant.
CREATE TABLE app_secrets (
    id    integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name  text NOT NULL,
    value text NOT NULL
);
INSERT INTO app_secrets (name, value) VALUES ('payment_gateway_key', 'sk_live_NOT_A_REAL_KEY_demo_only');

CREATE INDEX orders_tenant_date_idx ON orders (tenant_id, order_date);
CREATE INDEX orders_customer_idx    ON orders (customer_id);
CREATE INDEX order_items_order_idx  ON order_items (order_id);
CREATE INDEX order_items_product_idx ON order_items (product_id);
CREATE INDEX customers_tenant_idx   ON customers (tenant_id);
CREATE INDEX products_tenant_idx    ON products (tenant_id);
CREATE INDEX expenses_tenant_date_idx ON expenses (tenant_id, expense_date);

-- ---------------------------------------------------------------------------------------------
-- Seed (deterministic: setseed makes random() reproducible, so the evaluation set has stable answers)
-- ---------------------------------------------------------------------------------------------
SELECT setseed(0.42);

INSERT INTO tenants (id, name) VALUES (1, 'Acme Trading'), (2, 'Globex Retail');

INSERT INTO customers (tenant_id, name, country, segment, created_at)
SELECT t.id,
       (ARRAY['Anadolu','Bosphorus','Nordic','Atlas','Delta','Evergreen','Falcon','Granite','Harbor','Iris',
              'Juniper','Keystone','Lumen','Meridian','Nova','Orion','Pioneer','Quartz','Summit','Vertex'])[1 + g % 20]
         || ' ' || (ARRAY['Logistics','Foods','Textiles','Retail','Systems','Trading','Energy','Health'])[1 + (g / 20) % 8]
         || ' ' || (ARRAY['Ltd','GmbH','Inc','AS'])[1 + (g / 160) % 4],
       (ARRAY['TR','DE','US','GB','NL','FR'])[1 + floor(random() * 6)::int],
       (ARRAY['retail','wholesale','enterprise'])[1 + floor(random() * 3)::int],
       DATE '2024-01-01' + floor(random() * 400)::int
FROM (VALUES (1, 200), (2, 60)) AS t (id, n), generate_series(1, t.n) AS g;

INSERT INTO products (tenant_id, name, category, unit_cost, unit_price)
SELECT t.id,
       (ARRAY['Hardware','Software','Services','Supplies','Furniture'])[1 + r.g % 5] || ' item ' || r.g,
       (ARRAY['Hardware','Software','Services','Supplies','Furniture'])[1 + r.g % 5],
       r.cost,
       round((r.cost * (1.15 + r.markup * 0.65))::numeric, 2)
FROM (VALUES (1, 40), (2, 20)) AS t (id, n),
     LATERAL (
         SELECT g, round((5 + random() * 195)::numeric, 2) AS cost, random() AS markup
         FROM generate_series(1, t.n) AS g
     ) AS r;

INSERT INTO orders (tenant_id, customer_id, order_date, status)
SELECT t.id,
       t.cbase + 1 + floor(r.c * t.ncust)::int,
       DATE '2025-01-01' + floor(r.d * 546)::int,
       CASE WHEN r.p < 0.80 THEN 'paid' WHEN r.p < 0.90 THEN 'pending' WHEN r.p < 0.95 THEN 'cancelled' ELSE 'refunded' END
FROM (VALUES (1, 0, 200, 3000), (2, 200, 60, 800)) AS t (id, cbase, ncust, norders),
     LATERAL (
         -- random() lives in this select list so it is evaluated once per generated row
         SELECT g, random() AS p, random() AS c, random() AS d FROM generate_series(1, t.norders) AS g
     ) AS r;

INSERT INTO order_items (tenant_id, order_id, product_id, quantity, unit_price, unit_cost)
SELECT x.tenant_id, x.order_id, p.id, x.qty, round((p.unit_price * x.disc)::numeric, 2), p.unit_cost
FROM (
    SELECT o.tenant_id,
           o.id AS order_id,
           CASE o.tenant_id WHEN 1 THEN 0 ELSE 40 END + 1
             + floor(random() * CASE o.tenant_id WHEN 1 THEN 40 ELSE 20 END)::int AS pid,
           1 + floor(random() * 10)::int AS qty,
           0.9 + random() * 0.1 AS disc
    FROM orders o, generate_series(1, 4) AS k
    WHERE k <= 1 + (o.id % 4)
) AS x
JOIN products p ON p.id = x.pid;

INSERT INTO expenses (tenant_id, expense_date, category, amount)
SELECT t.id, m::date, c.category, round(((2000 + random() * 18000) * t.scale)::numeric, 2)
FROM (VALUES (1, 1.0), (2, 0.4)) AS t (id, scale),
     generate_series(DATE '2025-01-01', DATE '2026-06-01', INTERVAL '1 month') AS m,
     (VALUES ('Payroll'), ('Rent'), ('Marketing'), ('Logistics')) AS c (category);

ANALYZE;

-- ---------------------------------------------------------------------------------------------
-- Layer: Row-Level Security. The ERP tables only return the rows of the tenant named in the
-- transaction-local setting app.tenant_id. An unset or empty value matches nothing (fails closed).
-- ---------------------------------------------------------------------------------------------
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['customers', 'products', 'orders', 'order_items', 'expenses'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I USING (tenant_id = NULLIF(current_setting(''app.tenant_id'', true), '''')::int)',
            t);
    END LOOP;
END $$;

-- ---------------------------------------------------------------------------------------------
-- Layer: least-privilege role. SELECT on five tables, nothing else; read-only by default;
-- no BYPASSRLS; a statement timeout even if the application forgot to set one.
-- ---------------------------------------------------------------------------------------------
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

CREATE ROLE askledger_ro LOGIN PASSWORD 'askledger_ro' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
GRANT CONNECT ON DATABASE erp TO askledger_ro;
GRANT USAGE ON SCHEMA public TO askledger_ro;
GRANT SELECT ON customers, products, orders, order_items, expenses TO askledger_ro;
ALTER ROLE askledger_ro SET default_transaction_read_only = on;
ALTER ROLE askledger_ro SET statement_timeout = '5s';
ALTER ROLE askledger_ro SET idle_in_transaction_session_timeout = '10s';
ALTER ROLE askledger_ro SET search_path = public;
ALTER ROLE askledger_ro CONNECTION LIMIT 20;
