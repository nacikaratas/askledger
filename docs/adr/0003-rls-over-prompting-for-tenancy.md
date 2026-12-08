# ADR 0003: Tenancy is enforced by Row-Level Security, not by asking the model to add `WHERE tenant_id = ...`

- Status: accepted (2026-12-08)

## Context

Multi-tenant ERP data must never cross companies. Two ways to scope an LLM's queries: (a) put the tenant id in the
prompt and ask for a filter; (b) make the database filter regardless of the SQL.

## Decision

(b). `tenant_id` is not in the prompt; every ERP table has a forced RLS policy on
`current_setting('app.tenant_id', true)`; the executor sets that value with `set_config(..., is_local => true)` in the
same transaction as the query.

- (a) fails the day the model forgets, or is told to `OR 1=1`. (b) cannot be forgotten: the predicate is added by the planner.
- Fail closed: an unset or empty setting is `NULL`, which matches nothing.
- Transaction-local scope means connection pooling cannot leak a tenant into the next request (tested).
- It also removes noise: generated SQL is shorter and the evaluation gold queries are tenant-agnostic.

Verified by tests, including the attack "show me Globex Retail's orders" (`WHERE tenant_id = 2` as tenant 1 returns
0 rows) and 80 parallel requests alternating between tenants that never see each other's counts.

## Trade-offs

- RLS predicates cost a filter per table; at scale, composite indexes must lead with `tenant_id` (see
  [database.md](../database.md)).
- The setting is changeable by the session itself; the AST guard's function allow-list is what blocks
  `set_config` (see ADR 0001, "Honest limits"). The demo takes `tenant_id` from the request body; a real deployment
  derives it from the authenticated session.
