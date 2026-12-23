"""Tests for turn idempotency and concurrency guards.

These tests exercise the reservation protocol defined in
api-contract.md §Synchronisation Rules.
"""

from __future__ import annotations

import asyncio

import pytest
from httpx import AsyncClient


async def _make_session(client: AsyncClient) -> str:
    r = await client.post("/api/v1/sessions", json={})
    assert r.status_code == 201
    return r.json()["session_id"]


@pytest.mark.asyncio
async def test_idempotent_replay_returns_same_result(client: AsyncClient) -> None:
    """Same client_turn_id played twice → same response both times."""
    sid = await _make_session(client)

    r1 = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_idem", "text": "Hello Margaret."},
    )
    assert r1.status_code == 200

    r2 = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_idem", "text": "Hello Margaret."},
    )
    assert r2.status_code == 200

    # Exact same turn_id, message_ids and text must be returned.
    assert r1.json()["turn_id"] == r2.json()["turn_id"]
    assert (
        r1.json()["learner_message"]["message_id"]
        == r2.json()["learner_message"]["message_id"]
    )
    assert (
        r1.json()["margaret_message"]["message_id"]
        == r2.json()["margaret_message"]["message_id"]
    )


@pytest.mark.asyncio
async def test_turn_id_conflict_different_text(client: AsyncClient) -> None:
    """Same client_turn_id, different text → 409 turn_id_conflict."""
    sid = await _make_session(client)

    r1 = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_conflict", "text": "Original text."},
    )
    assert r1.status_code == 200

    r2 = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_conflict", "text": "Different text."},
    )
    assert r2.status_code == 409
    assert r2.json()["error"]["code"] == "turn_id_conflict"


@pytest.mark.asyncio
async def test_sequential_turns_work(client: AsyncClient) -> None:
    """Two different client_turn_ids submitted one after the other succeed."""
    sid = await _make_session(client)

    r1 = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_seq1", "text": "Hello."},
    )
    assert r1.status_code == 200

    r2 = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_seq2", "text": "How are you?"},
    )
    assert r2.status_code == 200


@pytest.mark.asyncio
async def test_idempotent_replay_does_not_call_adapter_twice(
    service,
) -> None:
    """Replay of an already-committed turn must not call the adapter again."""
    snapshot = await service.create_session("Test", False)
    sid = snapshot.session_id

    await service.add_turn(sid, "clt_replay", "Hello.")
    call_count_after_first = service._adapter.margaret_call_count

    await service.add_turn(sid, "clt_replay", "Hello.")
    call_count_after_second = service._adapter.margaret_call_count

    assert call_count_after_first == call_count_after_second == 1


@pytest.mark.asyncio
async def test_concurrent_same_id_reservation(store) -> None:
    """Concurrent reservation of the SAME client_turn_id: one succeeds,
    one raises TurnInProgressError."""
    from app.repository.session_store import TurnInProgressError, SessionStore
    from app.domain.models import _PENDING_SENTINEL

    session = await store.create("Test", False)
    sid = session.session_id
    # Activate it
    from app.services.character import build_opening_message
    from datetime import datetime, timezone
    opening = build_opening_message(datetime.now(timezone.utc))
    await store.activate(sid, opening)

    # Manually poke first reservation in
    await store.reserve_turn(sid, "clt_concurrent", "Hello.")

    # Second reservation of same id should raise TurnInProgressError
    with pytest.raises(TurnInProgressError):
        await store.reserve_turn(sid, "clt_concurrent", "Hello.")


@pytest.mark.asyncio
async def test_concurrent_different_id_reservation(store) -> None:
    """While one turn is pending, a different client_turn_id → conflict."""
    from app.repository.session_store import ConcurrentTurnConflictError
    from datetime import datetime, timezone
    from app.services.character import build_opening_message

    session = await store.create("Test", False)
    sid = session.session_id
    opening = build_opening_message(datetime.now(timezone.utc))
    await store.activate(sid, opening)

    # Reserve first turn slot
    await store.reserve_turn(sid, "clt_first", "Hello.")

    # Second different id while first is pending
    with pytest.raises(ConcurrentTurnConflictError):
        await store.reserve_turn(sid, "clt_second", "World.")
