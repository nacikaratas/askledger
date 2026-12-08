"""Static validation of model-written SQL, done on the parsed AST (never on the raw string).

The guard is the first of five layers (see docs/adr/0001). It does three things:

1. *Rejects* everything that is not one plain read-only query over catalog tables;
2. *Rewrites* the query: a LIMIT is always present and never above the cap;
3. *Re-emits* SQL from the AST. What runs is the guard's own rendering, not the model's text, so
   parser-differential tricks (comments, odd encodings, a second statement hidden after a ';')
   cannot smuggle anything past it.
"""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

DIALECT = "postgres"
DEFAULT_MAX_ROWS = 500

# Node types that mean "this is not a plain query". Resolved by name so a sqlglot upgrade that renames
# or drops one cannot silently disable the guard: unknown names are skipped, the root check still holds.
_FORBIDDEN_NODE_NAMES = (
    "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "AlterTable", "TruncateTable", "Command", "Copy",
    "Set", "SetItem", "Transaction", "Commit", "Rollback", "Use", "Pragma", "Describe", "Show", "Kill", "Grant",
    "Into",  # SELECT ... INTO new_table
    "Lock",  # FOR UPDATE / FOR SHARE take row locks
    "Parameter", "Placeholder", "SessionParameter",
    "CurrentUser", "CurrentSchema", "CurrentCatalog", "CurrentVersion", "SessionUser",
    "Pivot", "Unnest", "Lateral", "TableFromRows", "Values",
)  # fmt: skip
FORBIDDEN_NODES: tuple[type[exp.Expression], ...] = tuple(
    node for name in _FORBIDDEN_NODE_NAMES if isinstance(node := getattr(exp, name, None), type)
)

# sqlglot parses most real functions into typed nodes (exp.Sum, exp.DateTrunc ...); whatever it does not
# know becomes exp.Anonymous. pg_sleep, pg_read_file, set_config, lo_import, dblink ... all land there, so a
# short allow-list of anonymous names is the whole function policy.
ALLOWED_ANONYMOUS_FUNCTIONS = frozenset(
    {"date_part", "to_char", "greatest", "least", "initcap", "split_part", "ceil", "floor", "trunc", "sign"}
)


class UnsafeSqlError(ValueError):
    """The query is not allowed. The message is safe to show to the end user."""


@dataclass(frozen=True)
class GuardedSql:
    sql: str  # AST-rendered, LIMIT-capped: this is what gets executed
    tables: frozenset[str]
    limit_applied: bool  # True when the guard added or lowered the LIMIT


def validate(sql: str, allowed_tables: frozenset[str], max_rows: int = DEFAULT_MAX_ROWS) -> GuardedSql:
    """Return the guarded query or raise UnsafeSqlError."""
    if not sql.strip():
        raise UnsafeSqlError("Empty query.")
    try:
        statements = sqlglot.parse(sql, read=DIALECT)
    except SqlglotError as error:
        raise UnsafeSqlError(f"Not valid PostgreSQL: {str(error).splitlines()[0]}") from error
    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise UnsafeSqlError("Exactly one statement is allowed.")

    tree = statements[0]
    if not isinstance(tree, (exp.Select, exp.SetOperation, exp.Subquery)):
        raise UnsafeSqlError(f"Only SELECT queries are allowed (got {type(tree).__name__.upper()}).")

    for node in tree.walk():
        _check_node(node)
        node.comments = None  # comments are dropped from the re-emitted SQL: nothing to hide in them

    tables = _check_tables(tree, allowed_tables)
    limit_applied = _enforce_limit(tree, max_rows)
    return GuardedSql(sql=tree.sql(dialect=DIALECT), tables=tables, limit_applied=limit_applied)


def _check_node(node: exp.Expr) -> None:
    if isinstance(node, FORBIDDEN_NODES):
        raise UnsafeSqlError(f"Not allowed in a read-only question: {_describe(node)}.")
    if isinstance(node, exp.Anonymous) and str(node.name).lower() not in ALLOWED_ANONYMOUS_FUNCTIONS:
        raise UnsafeSqlError(f"Function not allowed: {str(node.name).lower()}().")
    if isinstance(node, exp.Cast) and _is_regclass(node):
        raise UnsafeSqlError("Casting to regclass is not allowed.")


def _describe(node: exp.Expr) -> str:
    if isinstance(node, exp.Into):
        return "SELECT ... INTO"
    if isinstance(node, exp.Lock):
        return "row locking (FOR UPDATE / SHARE)"
    return type(node).__name__.upper()


def _is_regclass(cast: exp.Cast) -> bool:
    return str(cast.to.this).upper() in {"REGCLASS", "REGPROC", "REGPROCEDURE", "REGOPER", "REGNAMESPACE"}


def _check_tables(tree: exp.Expression, allowed: frozenset[str]) -> frozenset[str]:
    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    used: set[str] = set()
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            raise UnsafeSqlError("Only plain tables can appear in FROM (no table functions).")
        name = table.name.lower()
        schema = table.args.get("db")
        catalog = table.args.get("catalog")
        is_cte = name in cte_names and schema is None and catalog is None
        if is_cte:
            continue
        if catalog is not None or (schema is not None and schema.name.lower() != "public"):
            raise UnsafeSqlError(f"Schema-qualified table not allowed: {table.sql(dialect=DIALECT)}.")
        if name not in allowed:
            raise UnsafeSqlError(f"Table not allowed: {name}. Allowed: {', '.join(sorted(allowed))}.")
        used.add(name)
    return frozenset(used)


def _enforce_limit(tree: exp.Expression, max_rows: int) -> bool:
    """Make sure the outermost query has a literal LIMIT <= max_rows. Returns True when it changed."""
    target = tree.this if isinstance(tree, exp.Subquery) else tree
    limit = target.args.get("limit")
    if isinstance(limit, exp.Limit):
        expression = limit.expression
        if isinstance(expression, exp.Literal) and expression.is_int and int(expression.name) <= max_rows:
            return False
    target.set("limit", exp.Limit(expression=exp.Literal.number(max_rows)))
    # A FETCH FIRST clause would race with the LIMIT; drop it in favour of the capped LIMIT.
    target.set("fetch", None)
    return True
