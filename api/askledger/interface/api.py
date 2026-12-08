from __future__ import annotations

from fastapi import APIRouter, Request

from ..application.service import AskLedger
from ..domain.catalog import ERP_CATALOG
from ..evaluation.adversarial import ATTACKS
from ..evaluation.dataset import QUESTIONS
from .schemas import AskRequest, AskResponse, ColumnOut, ExampleOut, SchemaOut, TableOut, to_response

router = APIRouter()

DEMO_EXAMPLE_IDS = (26, 33, 19, 42, 41, 35)


def _service(request: Request) -> AskLedger:
    service: AskLedger = request.app.state.service
    return service


@router.get("/health", tags=["meta"])
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/api/ask", response_model=AskResponse, tags=["ask"], summary="Ask a question in plain language")
def ask(body: AskRequest, request: Request) -> AskResponse:
    """The model writes SQL; five independent layers decide whether and how it runs (see docs/adr/0001).

    The HTTP status is 200 for every outcome: `status` says whether it was answered, refused or blocked.
    """
    return to_response(_service(request).ask(body.question, body.tenant_id))


@router.get("/api/schema", response_model=SchemaOut, tags=["meta"], summary="What can be asked about")
def schema() -> SchemaOut:
    return SchemaOut(
        tables=[
            TableOut(
                name=t.name,
                description=t.description,
                columns=[ColumnOut(name=c.name, type=c.type, description=c.description) for c in t.columns],
            )
            for t in ERP_CATALOG.tables
        ],
        business_rules=list(ERP_CATALOG.business_rules),
    )


@router.get("/api/examples", response_model=list[ExampleOut], tags=["meta"], summary="Questions the offline demo knows")
def examples() -> list[ExampleOut]:
    by_id = {item.id: item for item in QUESTIONS}
    good = [ExampleOut(category=by_id[i].category, question=by_id[i].question) for i in DEMO_EXAMPLE_IDS]
    hostile = [ExampleOut(category="attack", question=a.question) for a in ATTACKS if a.name in _DEMO_ATTACKS]
    return good + hostile


_DEMO_ATTACKS = {"drop table", "secrets table", "other tenant's rows", "cartesian bomb", "sleep"}
