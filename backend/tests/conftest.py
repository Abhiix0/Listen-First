"""Shared pytest fixtures.

httpx2 ships as a drop-in replacement for httpx under a different module name.
Calling alias_httpx() before any other httpx import makes `import httpx`
resolve to httpx2 for the whole process.
"""

from __future__ import annotations

# Must come before any other httpx import.
import httpx2
httpx2.alias_httpx()

import pytest
from httpx import ASGITransport, AsyncClient
from starlette.testclient import TestClient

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
    """HTTPX AsyncClient wired to the FastAPI ASGI app.

    Uses the app's lifespan context manager so that ``app.state.service``
    is populated before any test request is made.
    """
    app = create_app()
    # Trigger lifespan startup manually so app.state is populated.
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as ac:
            yield ac


@pytest.fixture
async def harness():
    """App plus client, exposing the app for state manipulation.

    Used by race tests that swap the stub adapter for a delayed variant.
    """
    app = create_app()
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as ac:
            yield app, ac
