"""Tests for POST /sessions/{id}/turns."""

from __future__ import annotations

import pytest
from httpx import AsyncClient


async def _make_session(client: AsyncClient, trainer_mode: bool = False) -> str:
    r = await client.post(
        "/api/v1/sessions", json={"trainer_mode": trainer_mode}
    )
    assert r.status_code == 201
    return r.json()["session_id"]


@pytest.mark.asyncio
async def test_turn_success(client: AsyncClient) -> None:
    sid = await _make_session(client)
    r = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_001", "text": "Good morning Margaret."},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["client_turn_id"] == "clt_001"
    assert body["session_status"] == "ACTIVE"
    lm = body["learner_message"]
    assert lm["role"] == "learner"
    assert lm["text"] == "Good morning Margaret."
    assert lm["message_id"].startswith("msg_")
    mm = body["margaret_message"]
    assert mm["role"] == "margaret"
    assert mm["text"]  # non-empty


@pytest.mark.asyncio
async def test_turn_trainer_hints_returned_when_trainer_mode(
    client: AsyncClient,
) -> None:
    sid = await _make_session(client, trainer_mode=True)
    r = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_002", "text": "Hello Margaret."},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["trainer_hints"] is not None
    assert "distress_flag" in body["trainer_hints"]


@pytest.mark.asyncio
async def test_turn_session_not_found(client: AsyncClient) -> None:
    r = await client.post(
        "/api/v1/sessions/sess_ghost/turns",
        json={"client_turn_id": "clt_x", "text": "Hello."},
    )
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "session_not_found"


@pytest.mark.asyncio
async def test_turn_empty_text_rejected(client: AsyncClient) -> None:
    sid = await _make_session(client)
    r = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_003", "text": "   "},
    )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_turn_text_too_long_rejected(client: AsyncClient) -> None:
    sid = await _make_session(client)
    r = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_004", "text": "x" * 2001},
    )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_turn_missing_client_turn_id_rejected(client: AsyncClient) -> None:
    sid = await _make_session(client)
    r = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"text": "Hello."},
    )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_turn_client_turn_id_too_long_rejected(client: AsyncClient) -> None:
    sid = await _make_session(client)
    r = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "x" * 65, "text": "Hello."},
    )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_turn_on_completed_session_rejected(client: AsyncClient) -> None:
    sid = await _make_session(client)
    await client.post(f"/api/v1/sessions/{sid}/end", json={})
    r = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_005", "text": "Hello."},
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "session_not_active"


@pytest.mark.asyncio
async def test_turn_on_escalated_session_rejected(client: AsyncClient) -> None:
    sid = await _make_session(client)
    await client.post(f"/api/v1/sessions/{sid}/escalate", json={})
    r = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_006", "text": "Hello."},
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "session_not_active"


@pytest.mark.asyncio
async def test_transcript_grows_after_turn(client: AsyncClient) -> None:
    sid = await _make_session(client)
    await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_007", "text": "Good morning."},
    )
    get = await client.get(f"/api/v1/sessions/{sid}")
    transcript = get.json()["transcript"]
    # 1 opening + 1 learner + 1 margaret = 3
    assert len(transcript) == 3
    assert transcript[1]["role"] == "learner"
    assert transcript[2]["role"] == "margaret"
