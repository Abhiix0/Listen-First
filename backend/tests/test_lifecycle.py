"""Tests for session lifecycle state machine.

Covers all valid and invalid transitions from api-contract.md §Session Lifecycle.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient


async def _make_session(client: AsyncClient, trainer_mode: bool = False) -> str:
    r = await client.post("/api/v1/sessions", json={"trainer_mode": trainer_mode})
    assert r.status_code == 201
    return r.json()["session_id"]


# ---------------------------------------------------------------------------
# Escalation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_escalate_active_session(client: AsyncClient) -> None:
    sid = await _make_session(client)
    r = await client.post(
        f"/api/v1/sessions/{sid}/escalate",
        json={"reason": "Learner appeared distressed"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ESCALATED"
    assert body["reason"] == "Learner appeared distressed"
    assert "support_message" in body


@pytest.mark.asyncio
async def test_escalate_idempotent(client: AsyncClient) -> None:
    sid = await _make_session(client)
    r1 = await client.post(f"/api/v1/sessions/{sid}/escalate", json={})
    r2 = await client.post(f"/api/v1/sessions/{sid}/escalate", json={})
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r1.json()["status"] == "ESCALATED"
    assert r2.json()["status"] == "ESCALATED"


@pytest.mark.asyncio
async def test_escalate_completed_session_fails(client: AsyncClient) -> None:
    sid = await _make_session(client)
    await client.post(f"/api/v1/sessions/{sid}/end", json={})
    r = await client.post(f"/api/v1/sessions/{sid}/escalate", json={})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "session_already_completed"


@pytest.mark.asyncio
async def test_escalate_not_found(client: AsyncClient) -> None:
    r = await client.post("/api/v1/sessions/sess_ghost/escalate", json={})
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# End
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_end_active_session(client: AsyncClient) -> None:
    sid = await _make_session(client)
    r = await client.post(f"/api/v1/sessions/{sid}/end", json={})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "COMPLETED"
    assert "ended_at" in body
    assert isinstance(body["evaluation_pending"], bool)


@pytest.mark.asyncio
async def test_end_escalated_session(client: AsyncClient) -> None:
    sid = await _make_session(client)
    await client.post(f"/api/v1/sessions/{sid}/escalate", json={})
    r = await client.post(f"/api/v1/sessions/{sid}/end", json={})
    assert r.status_code == 200
    assert r.json()["status"] == "COMPLETED"


@pytest.mark.asyncio
async def test_end_idempotent(client: AsyncClient) -> None:
    sid = await _make_session(client)
    r1 = await client.post(f"/api/v1/sessions/{sid}/end", json={})
    r2 = await client.post(f"/api/v1/sessions/{sid}/end", json={})
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r2.json()["evaluation_pending"] is False  # second call: no re-evaluation


@pytest.mark.asyncio
async def test_end_not_found(client: AsyncClient) -> None:
    r = await client.post("/api/v1/sessions/sess_ghost/end", json={})
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# No turns after terminal states
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_completed_session_is_terminal(client: AsyncClient) -> None:
    sid = await _make_session(client)
    await client.post(f"/api/v1/sessions/{sid}/end", json={})
    # Cannot add turns
    r = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_term", "text": "Hello."},
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "session_not_active"


@pytest.mark.asyncio
async def test_escalated_session_blocks_turns(client: AsyncClient) -> None:
    sid = await _make_session(client)
    await client.post(f"/api/v1/sessions/{sid}/escalate", json={})
    r = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_esc", "text": "Hello."},
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "session_not_active"


# ---------------------------------------------------------------------------
# GET after transitions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_reflects_escalated_status(client: AsyncClient) -> None:
    sid = await _make_session(client)
    await client.post(f"/api/v1/sessions/{sid}/escalate", json={})
    get = await client.get(f"/api/v1/sessions/{sid}")
    assert get.json()["status"] == "ESCALATED"


@pytest.mark.asyncio
async def test_get_reflects_completed_status(client: AsyncClient) -> None:
    sid = await _make_session(client)
    await client.post(f"/api/v1/sessions/{sid}/end", json={})
    get = await client.get(f"/api/v1/sessions/{sid}")
    assert get.json()["status"] == "COMPLETED"


# ---------------------------------------------------------------------------
# State machine via repository directly
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_store_created_to_active(store) -> None:
    from app.domain.enums import SessionStatus
    from app.services.character import build_opening_message
    from datetime import datetime, timezone

    session = await store.create("Test", False)
    assert session.status == SessionStatus.CREATED

    opening = build_opening_message(datetime.now(timezone.utc))
    snapshot = await store.activate(session.session_id, opening)
    assert snapshot.status == SessionStatus.ACTIVE
    assert len(snapshot.transcript) == 1


@pytest.mark.asyncio
async def test_store_snapshot_is_immutable_copy(store) -> None:
    """Modifying the snapshot list must not affect the stored session."""
    from app.services.character import build_opening_message
    from datetime import datetime, timezone

    session = await store.create("Test", False)
    opening = build_opening_message(datetime.now(timezone.utc))
    snapshot1 = await store.activate(session.session_id, opening)

    # Mutate the snapshot's transcript list (should not affect stored session).
    snapshot1.transcript.clear()  # type: ignore[attr-defined]  # frozen=True raises

    snapshot2 = await store.get_snapshot(session.session_id)
    # Frozen model — mutation raises; just verify the second snapshot is intact.
    assert len(snapshot2.transcript) == 1


@pytest.mark.asyncio
async def test_store_session_count_tracks_creates(store) -> None:
    assert store.session_count == 0
    await store.create("A", False)
    assert store.session_count == 1
    await store.create("B", False)
    assert store.session_count == 2


@pytest.mark.asyncio
async def test_store_capacity_exceeded(store) -> None:
    """Creating more than MAX_SESSIONS raises CapacityExceededError."""
    from app.domain.models import MAX_SESSIONS
    from app.repository.session_store import CapacityExceededError

    # Fill to cap.
    for _ in range(MAX_SESSIONS):
        await store.create("x", False)

    with pytest.raises(CapacityExceededError):
        await store.create("overflow", False)


@pytest.mark.asyncio
async def test_store_expired_session_not_found(store) -> None:
    """Sessions past the idle expiry are treated as not found."""
    from datetime import datetime, timezone, timedelta
    from app.repository.session_store import SessionNotFoundError, SessionStore

    past = datetime.now(timezone.utc) - timedelta(hours=3)
    now = datetime.now(timezone.utc)
    # Call 1: create() stamps created_at with `past`.
    # Call 2: _is_expired() during get_snapshot() reads `now`.
    clock_reads = iter([past, now])

    def fixed_clock():
        return next(clock_reads)

    expired_store = SessionStore(clock=fixed_clock)
    session = await expired_store.create("Test", False)
    sid = session.session_id

    # last_activity_at == past; the lookup three hours later must 404.
    with pytest.raises(SessionNotFoundError):
        await expired_store.get_snapshot(sid)
