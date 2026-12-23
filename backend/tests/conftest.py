"""Shared pytest fixtures.

httpx2 ships as a drop-in replacement for httpx under a different module name.
Calling alias_httpx() before any other httpx import makes `import httpx`
resolve to httpx2 for the whole process.

All tests run offline (STUB adapter). The MARGARET_ALLOW_STUB flag is set
on settings before any create_app() call so the lifespan always finds a
valid adapter without requiring GEMINI_API_KEY.
"""

from __future__ import annotations

# Must come before any other httpx import.
import httpx2
httpx2.alias_httpx()

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import settings
# Activate the stub before create_app() is ever called.
settings.allow_stub = True

from app.main import create_app
from app.repository.session_store import SessionStore
from app.services.gemini_adapter import FakeGeminiAdapter
from app.services.session_service import SessionService


@pytest.fixture
def fake_adapter() -> FakeGeminiAdapter:
    return FakeGeminiAdapter()


@pytest.fixture
def store() -> SessionStore:
    return SessionStore()


@pytest.fixture
def service(store: SessionStore, fake_adapter: FakeGeminiAdapter) -> SessionService:
    return SessionService(store=store, adapter=fake_adapter)


@pytest.fixture
async def client():
    """HTTPX AsyncClient wired to the FastAPI ASGI app (STUB adapter)."""
    app = create_app()
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as ac:
            yield ac


@pytest.fixture
async def harness():
    """App plus client, exposing the app for adapter swapping in race tests."""
    app = create_app()
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as ac:
            yield app, ac
