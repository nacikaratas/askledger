from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ..application.service import AskLedger
from ..composition import build_service
from ..config import Settings
from .api import router


def create_app(service: AskLedger, cors_origins: str = "http://localhost:3001") -> FastAPI:
    app = FastAPI(
        title="askledger",
        version="1.0.0",
        description=(
            "Safe text-to-SQL over ERP data. The LLM is untrusted; the guard, role, RLS, cost gate and timeout are not."
        ),
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in cors_origins.split(",") if o.strip()],
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )
    app.state.service = service
    app.include_router(router)
    return app


def app_factory() -> FastAPI:
    settings = Settings()
    return create_app(build_service(settings), settings.cors_origins)
