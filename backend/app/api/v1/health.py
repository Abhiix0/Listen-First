"""GET /api/v1/health endpoint.

Returns process liveness status and version.  Does NOT:
- Call Gemini.
- Expose the API key or any secret.
- Perform paid operations.

The ``degraded`` status is reserved for future use (e.g., a startup Gemini
probe result cached at lifespan time).  In Phase 01 it is always ``ok``.
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.config import settings

router = APIRouter()


@router.get("/health", summary="Process health check")
async def health() -> JSONResponse:
    """Return process health.  Always 200 in Phase 01."""
    return JSONResponse(
        status_code=200,
        content={
            "status": "ok",
            "version": settings.app_version,
            "timestamp": datetime.now(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%S.000Z"
            ),
        },
    )
