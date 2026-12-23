"""FastAPI application factory.

The application uses the lifespan context manager (FastAPI/Starlette
recommended pattern) to initialise and tear down shared resources.

Dependency injection
--------------------
``app.state.service`` holds the ``SessionService`` instance for the process
lifetime.  API endpoints retrieve it via ``request.app.state.service``.

The ``SessionService`` is built with a ``FakeGeminiAdapter`` when
``GEMINI_API_KEY`` is absent, allowing the full backend to run offline.
Phase 03 wires in the ``RealGeminiAdapter`` when the key is present.

CORS
----
Only the explicit origin in ``settings.cors_origin`` is allowed.  Wildcard
origins are intentionally not used.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import router as v1_router
from app.config import settings
from app.repository.session_store import SessionStore
from app.services.gemini_adapter import FakeGeminiAdapter
from app.services.session_service import SessionService


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialise application-scoped resources on startup."""
    store = SessionStore()
    # Phase 01-02: always use the fake adapter.
    # Phase 03 will swap in RealGeminiAdapter when gemini_configured is True.
    adapter = FakeGeminiAdapter()
    app.state.service = SessionService(store=store, adapter=adapter)
    yield
    # Teardown: nothing to close in-memory, but the hook is here for Phase 03
    # when the real adapter may hold a client session.


def create_app() -> FastAPI:
    app = FastAPI(
        title="MARGARET API",
        description=(
            "Backend for the MARGARET care training simulation. "
            "See /docs for interactive API documentation."
        ),
        version=settings.app_version,
        lifespan=lifespan,
        # Prevent internal server details from leaking in 500 responses.
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.cors_origin],
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-Request-ID"],
    )

    app.include_router(v1_router)

    return app


app = create_app()
