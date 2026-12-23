"""Tests for evaluation flow after session end."""

from __future__ import annotations

import asyncio

import pytest
from httpx import AsyncClient

from app.services.gemini_adapter import FakeGeminiAdapter
from app.repository.session_store import SessionStore
from app.services.session_service import SessionService


async def _make_and_end(client: AsyncClient) -> tuple[str, dict]:
    r = await client.post("/api/v1/sessions", json={})
    sid = r.json()["session_id"]
    await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_e1", "text": "Good morning Margaret."},
    )
    end = await client.post(f"/api/v1/sessions/{sid}/end", json={})
    return sid, end.json()


@pytest.mark.asyncio
async def test_end_response_has_evaluation_pending(client: AsyncClient) -> None:
    _, body = await _make_and_end(client)
    assert body["evaluation_pending"] is True


@pytest.mark.asyncio
async def test_evaluation_stored_after_async_task(client: AsyncClient) -> None:
    """After end, poll GET until evaluation is populated."""
    sid, _ = await _make_and_end(client)

    # Give the background task a moment to complete.
    for _ in range(20):
        await asyncio.sleep(0.05)
        get = await client.get(f"/api/v1/sessions/{sid}")
        if get.json()["evaluation"] is not None:
            break

    body = get.json()
    assert body["evaluation"] is not None
    ev = body["evaluation"]
    assert "communication" in ev["dimensions"]
    assert "consent" in ev["dimensions"]
    assert "dignity" in ev["dimensions"]


@pytest.mark.asyncio
async def test_evaluation_error_stored_on_adapter_failure() -> None:
    """When the adapter raises, evaluation_error is stored instead of crashing."""
    adapter = FakeGeminiAdapter(
        raise_on_evaluation=RuntimeError("upstream timeout")
    )
    store = SessionStore()
    service = SessionService(store=store, adapter=adapter)

    snapshot = await service.create_session("Test", False)
    sid = snapshot.session_id

    end_result = await service.end_session(sid)
    assert end_result.evaluation_pending is True

    # Let background task run.
    for _ in range(20):
        await asyncio.sleep(0.05)
        snap = await store.get_snapshot(sid)
        if snap.evaluation_error is not None:
            break

    snap = await store.get_snapshot(sid)
    assert snap.evaluation is None
    assert snap.evaluation_error is not None
    assert "upstream timeout" in snap.evaluation_error


@pytest.mark.asyncio
async def test_second_end_does_not_re_evaluate() -> None:
    """Second POST /end returns evaluation_pending: false and does not call adapter again."""
    adapter = FakeGeminiAdapter()
    store = SessionStore()
    service = SessionService(store=store, adapter=adapter)

    snapshot = await service.create_session("Test", False)
    sid = snapshot.session_id

    await service.end_session(sid)

    # Wait for first evaluation.
    for _ in range(20):
        await asyncio.sleep(0.05)
        snap = await store.get_snapshot(sid)
        if snap.evaluation is not None:
            break

    first_call_count = adapter.evaluation_call_count

    second = await service.end_session(sid)
    assert second.evaluation_pending is False

    # No new evaluation call.
    assert adapter.evaluation_call_count == first_call_count


@pytest.mark.asyncio
async def test_evaluation_on_escalated_then_ended_session() -> None:
    """Escalate then end → evaluation marks session_escalated=True."""
    adapter = FakeGeminiAdapter()
    store = SessionStore()
    service = SessionService(store=store, adapter=adapter)

    snapshot = await service.create_session("Test", False)
    sid = snapshot.session_id

    await service.escalate_session(sid, "test reason")
    end_result = await service.end_session(sid)
    assert end_result.evaluation_pending is True

    for _ in range(20):
        await asyncio.sleep(0.05)
        snap = await store.get_snapshot(sid)
        if snap.evaluation is not None:
            break

    snap = await store.get_snapshot(sid)
    assert snap.evaluation is not None
    assert snap.evaluation.session_escalated is True
