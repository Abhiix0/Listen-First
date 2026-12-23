"""Tests for POST /sessions and GET /sessions/{id}."""

from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_create_session_minimal(client: AsyncClient) -> None:
    """POST /sessions with no body returns 201 with ACTIVE status."""
    response = await client.post("/api/v1/sessions", json={})
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "ACTIVE"
    assert body["session_id"].startswith("sess_")
    assert body["trainer_mode"] is False
    assert "created_at" in body
    opening = body["opening_message"]
    assert opening["role"] == "margaret"
    assert "hello" in opening["text"].lower()
    assert opening["message_id"].startswith("msg_")


@pytest.mark.asyncio
async def test_create_session_with_learner_name(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/sessions", json={"learner_name": "Alex", "trainer_mode": True}
    )
    assert response.status_code == 201
    body = response.json()
    assert body["trainer_mode"] is True
    assert body["status"] == "ACTIVE"


@pytest.mark.asyncio
async def test_create_session_learner_name_too_long(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/sessions", json={"learner_name": "A" * 101}
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_create_session_blank_name_becomes_learner(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/sessions", json={"learner_name": "   "}
    )
    assert response.status_code == 201


@pytest.mark.asyncio
async def test_get_session_not_found(client: AsyncClient) -> None:
    response = await client.get("/api/v1/sessions/sess_does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "session_not_found"
    assert "request_id" in body["error"]


@pytest.mark.asyncio
async def test_get_session_returns_state(client: AsyncClient) -> None:
    create = await client.post("/api/v1/sessions", json={"learner_name": "Sam"})
    session_id = create.json()["session_id"]

    get = await client.get(f"/api/v1/sessions/{session_id}")
    assert get.status_code == 200
    body = get.json()
    assert body["session_id"] == session_id
    assert body["status"] == "ACTIVE"
    assert len(body["transcript"]) == 1  # opening message only
    assert body["transcript"][0]["role"] == "margaret"
    assert body["evaluation"] is None


@pytest.mark.asyncio
async def test_get_session_trainer_hints_present_when_trainer_mode(
    client: AsyncClient,
) -> None:
    create = await client.post(
        "/api/v1/sessions", json={"trainer_mode": True}
    )
    session_id = create.json()["session_id"]
    get = await client.get(f"/api/v1/sessions/{session_id}")
    body = get.json()
    assert "trainer_hints" in body
    assert "distress_flag" in body["trainer_hints"]


@pytest.mark.asyncio
async def test_two_sessions_are_independent(client: AsyncClient) -> None:
    r1 = await client.post("/api/v1/sessions", json={})
    r2 = await client.post("/api/v1/sessions", json={})
    assert r1.json()["session_id"] != r2.json()["session_id"]
