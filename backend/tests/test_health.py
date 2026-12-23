"""Tests for GET /api/v1/health."""

from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health_returns_ok(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"] == "0.1.0"
    assert "timestamp" in body


@pytest.mark.asyncio
async def test_health_no_secrets(client: AsyncClient) -> None:
    """Health response must not contain any API key or secret."""
    response = await client.get("/api/v1/health")
    text = response.text
    assert "api_key" not in text.lower()
    assert "gemini_api_key" not in text.lower()
    assert "your_gemini" not in text.lower()


@pytest.mark.asyncio
async def test_health_echoes_request_id(client: AsyncClient) -> None:
    rid = "req_test-health-123"
    response = await client.get(
        "/api/v1/health", headers={"X-Request-ID": rid}
    )
    # Health doesn't echo request ID in body but the middleware should not break.
    assert response.status_code == 200
