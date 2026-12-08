from __future__ import annotations

from askledger.application.ports import DatabaseError, QueryResult


class ScriptedLLM:
    """Returns the queued replies in order and records every prompt it was given."""

    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.prompts: list[tuple[str, str]] = []

    def generate(self, system: str, user: str) -> str:
        self.prompts.append((system, user))
        return self.replies.pop(0)


class ObedientLLM:
    """A worst-case 'jailbroken' model: it writes whatever SQL follows the marker `SQL:` in the question."""

    def generate(self, system: str, user: str) -> str:
        return f"```sql\n{user.split('SQL:', 1)[1].strip()}\n```" if "SQL:" in user else "CANNOT_ANSWER"


class FakeExecutor:
    def __init__(self, cost: float = 10.0, result: QueryResult | None = None, errors: list[str] | None = None) -> None:
        self.cost = cost
        self.result = result or QueryResult(("n",), ((1,),), False, 1.0)
        self.errors = list(errors or [])
        self.ran: list[tuple[str, int]] = []

    def estimate_cost(self, sql: str, tenant_id: int) -> float:
        return self.cost

    def run(self, sql: str, tenant_id: int, max_rows: int) -> QueryResult:
        self.ran.append((sql, tenant_id))
        if self.errors:
            raise DatabaseError(self.errors.pop(0))
        return self.result
