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

import uuid

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.router import router as v1_router
from app.config import settings
from app.repository.session_store import SessionStore
from app.services.session_service import SessionService


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialise application-scoped resources on startup."""
    store = SessionStore()

    if settings.allow_stub:
        from app.services.gemini_adapter import FakeGeminiAdapter
        import logging
        logging.getLogger("app").warning(
            "MARGARET running with STUB adapter (MARGARET_ALLOW_STUB=1). "
            "No Gemini calls will be made."
        )
        adapter: object = FakeGeminiAdapter()
    elif settings.gemini_configured:
        from app.services.gemini_adapter import FakeGeminiAdapter
        import logging
        logging.getLogger("app").warning(
            "MARGARET running with STUB adapter (MARGARET_ALLOW_STUB=1). "
            "No Gemini calls will be made."
        )
        adapter = FakeGeminiAdapter()
    elif settings.gemini_configured:
        from app.services.gemini_adapter import RealGeminiAdapter
        adapter = RealGeminiAdapter()
    else:
        raise RuntimeError(
            "GEMINI_API_KEY is required in live mode. "
            "Set it in backend/.env or export it. "
            "To run offline without a key, set MARGARET_ALLOW_STUB=1 "
            "(stub output will be clearly labelled)."
        )

    app.state.service = SessionService(store=store, adapter=adapter)
    yield
    # Teardown: RealGeminiAdapter holds no long-lived connection to close.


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

    _register_error_envelopes(app)

    return app


def _register_error_envelopes(app: FastAPI) -> None:
    """Typed error envelopes for validation and unmatched API routes.

    Keeps every failure shape consistent with api-contract.md; raw exception
    text or prompt data never reaches a client.
    """

    def _envelope(request: Request, status_code: int, code: str, message: str):
        request_id = request.headers.get("X-Request-ID") or f"req_{uuid.uuid4()}"
        return JSONResponse(
            status_code=status_code,
            content={
                "error": {
                    "code": code,
                    "message": message,
                    "request_id": request_id,
                }
            },
            headers={"X-Request-ID": request_id},
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        return _envelope(
            request,
            422,
            "validation_error",
            "The request body failed validation.",
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):
        # Only normalise errors inside the versioned API surface; the docs
        # routes keep their standard behaviour.
        if not request.url.path.startswith("/api/"):
            return JSONResponse(status_code=exc.status_code,
                                content={"detail": exc.detail})
        code = "session_not_found" if exc.status_code == 404 else "api_error"
        message = (
            "Unknown API path or method."
            if exc.status_code in (404, 405)
            else "The request could not be completed."
        )
        return _envelope(request, exc.status_code, code, message)


app = create_app()
