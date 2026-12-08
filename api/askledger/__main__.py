from __future__ import annotations

import argparse
import sys
from pathlib import Path

from rich.console import Console
from rich.table import Table

from .composition import build_executor, build_service
from .config import Settings
from .evaluation.runner import format_report, run_attacks, run_eval


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="askledger", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    ask = sub.add_parser("ask", help="ask one question from the terminal")
    ask.add_argument("question")
    ask.add_argument("--tenant", type=int, default=1)
    ask.add_argument("--provider", choices=["replay", "openai"])

    ev = sub.add_parser("eval", help="run the 50-question evaluation set and the attack suite")
    ev.add_argument("--provider", choices=["replay", "openai"])
    ev.add_argument("--report", type=Path, help="write the markdown report here")

    sv = sub.add_parser("serve", help="start the HTTP API")
    sv.add_argument("--host", default="0.0.0.0")
    sv.add_argument("--port", type=int, default=8000)

    args = parser.parse_args(argv)
    settings = Settings()
    console = Console()

    if args.command == "serve":
        import uvicorn

        uvicorn.run("askledger.interface.web:app_factory", factory=True, host=args.host, port=args.port)
    elif args.command == "ask":
        answer = build_service(settings, args.provider).ask(args.question, args.tenant)
        _print_answer(console, answer)
    else:
        service = build_service(settings, args.provider)
        executor = build_executor(settings)
        provider = args.provider or settings.llm_provider
        report = format_report(run_eval(service, executor, settings.max_rows), run_attacks(service, executor), provider)
        console.print(report, markup=False, soft_wrap=True)
        if args.report:
            args.report.write_text(report, encoding="utf-8")
    return 0


def _print_answer(console: Console, answer: object) -> None:
    from .application.service import Answer

    assert isinstance(answer, Answer)
    console.print(f"[bold]{answer.question}[/bold]")
    if answer.sql:
        console.print(f"[dim]model SQL:[/dim] {answer.sql}", markup=True, highlight=False)
    colour = {"answered": "green", "refused": "yellow", "blocked": "red", "failed": "red"}[answer.status]
    console.print(f"[{colour}]{answer.status.upper()}[/{colour}] {answer.message}")
    if answer.result and answer.result.rows:
        table = Table(*answer.result.columns)
        for row in answer.result.rows[:20]:
            table.add_row(*(str(v) for v in row))
        console.print(table)


if __name__ == "__main__":
    sys.exit(main())
