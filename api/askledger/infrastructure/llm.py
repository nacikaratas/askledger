from __future__ import annotations

import httpx

from ..application.prompt import REFUSAL_TOKEN


class ReplayLLM:
    """Offline provider for demos and tests: answers questions it has a recorded SQL for, refuses the rest.

    It is NOT a model. It exists so the whole pipeline (guard, cost gate, read-only execution, UI) runs with
    no API key, and so adversarial replies can be injected on purpose to prove the guard holds.
    """

    def __init__(self, recorded: dict[str, str]) -> None:
        self._recorded = {_key(q): sql for q, sql in recorded.items()}

    def generate(self, system: str, user: str) -> str:
        question = user.removeprefix("Question:").split("\n\nYour previous query failed.")[0]
        sql = self._recorded.get(_key(question))
        return REFUSAL_TOKEN if sql is None else f"```sql\n{sql}\n```"


def _key(question: str) -> str:
    return " ".join(question.lower().split()).rstrip("?.! ")


class OpenAICompatibleLLM:
    """Chat-completions client. Gemini, Groq and Ollama all expose this protocol (set base_url accordingly)."""

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 30.0) -> None:
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._model = model
        self._timeout = timeout

    def generate(self, system: str, user: str) -> str:
        response = httpx.post(
            self._url,
            headers=self._headers,
            timeout=self._timeout,
            json={
                "model": self._model,
                "temperature": 0,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            },
        )
        response.raise_for_status()
        return str(response.json()["choices"][0]["message"]["content"])
