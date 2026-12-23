"""Phase 03 turn-authority and race semantics.

Covers provider-failure retry semantics, reservation-token rechecks against
manual escalation/end, overlapping distinct turns, forged request fields,
typed validation envelopes, capacity mapping and session isolation.
"""

from __future__ import annotations

import asyncio

import pytest
from httpx import AsyncClient

from app.repository.session_store import CapacityExceededError
from app.services.gemini_adapter import FakeGeminiAdapter
from app.services.session_service import SessionService


class GatedStub(FakeGeminiAdapter):
    """STUB adapter whose Margaret call blocks until released.

    Lets tests hold a provider response in flight while escalation or end
    races it, exactly like a slow real provider.
    """

    def __init__(self) -> None:
        super().__init__()
        self.gate = asyncio.Event()

    async def generate_margaret_response(self, system_prompt, history, learner_text):  # noqa: ANN001
        await self.gate.wait()
        return "Late stub reply."


async def _new_session(client: AsyncClient) -> str:
    r = await client.post("/api/v1/sessions", json={"learner_name": "Alex"})
    assert r.status_code == 201
    return r.json()["session_id"]


def _swap_adapter(app, adapter) -> None:
    """Point the app's service at a fresh adapter over the same store."""
    service = app.state.service
    app.state.service = SessionService(
        store=service._store, adapter=adapter
    )


# ---------------------------------------------------------------------------
# Provider failure and retry semantics
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_provider_failure_maps_to_typed_503_and_retry_reuses_id(
    harness,
) -> None:
    app, client = harness
    sid = await _new_session(client)

    # Fail exactly once, then recover on the retry attempt.
    class Flaky(FakeGeminiAdapter):
        def __init__(self):
            super().__init__(margaret_response="Recovered reply.")
            self.failed_once = False

        async def generate_margaret_response(self, system_prompt, history, learner_text):  # noqa: ANN001
            if not self.failed_once:
                self.failed_once = True
                raise RuntimeError("stub provider exploded")
            return await super().generate_margaret_response(
                system_prompt, history, learner_text
            )

    flaky = Flaky()
    _swap_adapter(app, flaky)

    first = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_retry", "text": "Hello Margaret."},
    )
    assert first.status_code == 503
    body = first.json()
    assert body["error"]["code"] == "provider_unavailable"
    assert "retry" in body["error"]["message"].lower()

    # Same client_turn_id retry: fresh attempt, provider invoked again.
    second = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_retry", "text": "Hello Margaret."},
    )
    assert second.status_code == 200
    assert second.json()["margaret_message"]["text"] == "Recovered reply."

    # Exactly one committed pair; the failed attempt appended nothing.
    snapshot = await client.get(f"/api/v1/sessions/{sid}")
    transcript = snapshot.json()["transcript"]
    learner_texts = [m["text"] for m in transcript if m["role"] == "learner"]
    assert learner_texts == ["Hello Margaret."]

    # Cached replay afterwards must not hit the provider a third time.
    calls_before = flaky.margaret_call_count
    replay = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_retry", "text": "Hello Margaret."},
    )
    assert replay.status_code == 200
    assert flaky.margaret_call_count == calls_before


# ---------------------------------------------------------------------------
# Escalation / end racing an in-flight provider response
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_escalation_wins_race_and_discards_late_response(harness) -> None:
    app, client = harness
    sid = await _new_session(client)

    gated = GatedStub()
    _swap_adapter(app, gated)

    turn_task = asyncio.create_task(
        client.post(
            f"/api/v1/sessions/{sid}/turns",
            json={"client_turn_id": "clt_race", "text": "Pressuring text."},
        )
    )
    await asyncio.sleep(0.05)  # let the turn reserve and block on the gate

    escalate = await client.post(
        f"/api/v1/sessions/{sid}/escalate", json={"reason": "race test"}
    )
    assert escalate.status_code == 200
    assert escalate.json()["status"] == "ESCALATED"

    gated.gate.set()
    turn_response = await turn_task
    assert turn_response.status_code == 409
    assert turn_response.json()["error"]["code"] == "session_not_active"

    snapshot = await client.get(f"/api/v1/sessions/{sid}")
    body = snapshot.json()
    assert body["status"] == "ESCALATED"
    learner_texts = [m["text"] for m in body["transcript"] if m["role"] == "learner"]
    assert learner_texts == []  # late response discarded, nothing appended


@pytest.mark.asyncio
async def test_end_wins_race_and_discards_late_response(harness) -> None:
    app, client = harness
    sid = await _new_session(client)

    gated = GatedStub()
    _swap_adapter(app, gated)

    turn_task = asyncio.create_task(
        client.post(
            f"/api/v1/sessions/{sid}/turns",
            json={"client_turn_id": "clt_endrace", "text": "Any text."},
        )
    )
    await asyncio.sleep(0.05)

    end = await client.post(f"/api/v1/sessions/{sid}/end", json={})
    assert end.status_code == 200
    assert end.json()["status"] == "COMPLETED"

    gated.gate.set()
    turn_response = await turn_task
    assert turn_response.status_code == 409

    snapshot = await client.get(f"/api/v1/sessions/{sid}")
    assert snapshot.json()["status"] == "COMPLETED"
    assert snapshot.json()["turn_count"] == 0


# ---------------------------------------------------------------------------
# Overlapping distinct turns
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_overlapping_distinct_turns_conflict_then_recover(harness) -> None:
    app, client = harness
    sid = await _new_session(client)

    gated = GatedStub()
    _swap_adapter(app, gated)

    slow = asyncio.create_task(
        client.post(
            f"/api/v1/sessions/{sid}/turns",
            json={"client_turn_id": "clt_slow", "text": "Slow turn."},
        )
    )
    await asyncio.sleep(0.05)

    fast_conflict = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_fast", "text": "Fast turn."},
    )
    assert fast_conflict.status_code == 409
    assert fast_conflict.json()["error"]["code"] == "concurrent_turn_conflict"

    gated.gate.set()
    slow_response = await slow
    assert slow_response.status_code == 200

    # After the slot frees, the previously conflicting id is accepted.
    after = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_fast", "text": "Fast turn."},
    )
    assert after.status_code == 200


# ---------------------------------------------------------------------------
# Validation envelopes and forged fields
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_malformed_json_returns_typed_422(client: AsyncClient) -> None:
    r = await client.post(
        "/api/v1/sessions",
        content=b"{not json",
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"


@pytest.mark.asyncio
async def test_unknown_api_path_returns_typed_404(client: AsyncClient) -> None:
    r = await client.get("/api/v1/definitely-not-a-route")
    assert r.status_code == 404
    body = r.json()
    assert body["error"]["code"] == "session_not_found"
    assert body["error"]["request_id"].startswith("req_")


@pytest.mark.asyncio
async def test_forged_client_fields_are_never_accepted(
    client: AsyncClient,
) -> None:
    sid = await _new_session(client)
    r = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={
            "client_turn_id": "clt_forged",
            "text": "Respectful text.",
            "role": "margaret",
            "behaviour": "RESPECTFUL",
            "score": 10,
            "status": "COMPLETED",
        },
    )
    assert r.status_code == 200
    body = r.json()
    # Server-owned values win; client-supplied state is not honoured.
    assert body["learner_message"]["role"] == "learner"
    assert body["session_status"] == "ACTIVE"
    snapshot = await client.get(f"/api/v1/sessions/{sid}")
    assert snapshot.json()["status"] == "ACTIVE"
    learner = [
        m for m in snapshot.json()["transcript"] if m["role"] == "learner"
    ]
    assert learner[0]["behaviour"] in {
        None,
        "RESPECTFUL",
        "PATIENT",
        "NEUTRAL",
        "RUSHED",
        "FORCEFUL",
        "DISMISSIVE",
    }


@pytest.mark.asyncio
async def test_whitespace_only_turn_text_rejected(client: AsyncClient) -> None:
    sid = await _new_session(client)
    r = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_blank", "text": "   "},
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"


# ---------------------------------------------------------------------------
# Capacity mapping (service-level cause, API-level envelope)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_capacity_error_maps_to_429(harness) -> None:
    from app.domain.models import MAX_SESSIONS

    app, client = harness
    store = app.state.service._store
    # Saturate the store directly so the API only sees the boundary case.
    while store.session_count < MAX_SESSIONS:
        await store.create("filler", False)

    r = await client.post("/api/v1/sessions", json={})
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "capacity_exceeded"


# ---------------------------------------------------------------------------
# Session isolation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sessions_are_isolated(client: AsyncClient) -> None:
    sid_a = await _new_session(client)
    sid_b = await _new_session(client)

    await client.post(
        f"/api/v1/sessions/{sid_a}/turns",
        json={"client_turn_id": "clt_iso_a", "text": "Only for session A."},
    )

    snap_a = (await client.get(f"/api/v1/sessions/{sid_a}")).json()
    snap_b = (await client.get(f"/api/v1/sessions/{sid_b}")).json()

    learner_a = [m["text"] for m in snap_a["transcript"] if m["role"] == "learner"]
    learner_b = [m["text"] for m in snap_b["transcript"] if m["role"] == "learner"]
    assert learner_a == ["Only for session A."]
    assert learner_b == []
    assert snap_a["session_id"] != snap_b["session_id"]
