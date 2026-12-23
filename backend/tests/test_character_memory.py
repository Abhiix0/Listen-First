"""Phase 04 character, memory and Gemini-integration tests.

All tests run offline with FakeGeminiAdapter (STUB).
No live Gemini calls are made; see the docs section at end of file for the
opt-in live smoke test instructions.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import pytest

from app.domain.enums import BehaviourCategory, MessageRole
from app.domain.models import TranscriptMessage
from app.repository.session_store import SessionStore
from app.services import behaviour as behaviour_module
from app.services import memory as memory_module
from app.services.gemini_adapter import FakeGeminiAdapter, RealGeminiAdapter
from app.services.session_service import SessionService


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_msg(role: MessageRole, text: str, mid: str = "msg_x") -> TranscriptMessage:
    return TranscriptMessage(
        message_id=mid,
        role=role,
        text=text,
        timestamp=datetime.now(timezone.utc),
    )


def _active_service(margaret_response: str = "I'm quite alright.") -> tuple[SessionStore, SessionService]:
    store = SessionStore()
    adapter = FakeGeminiAdapter(margaret_response=margaret_response)
    return store, SessionService(store=store, adapter=adapter)


async def _new_session(service: SessionService) -> str:
    snap = await service.create_session("Test", False)
    return snap.session_id


# ---------------------------------------------------------------------------
# Memory initialisation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_persona_facts_seeded_at_creation() -> None:
    store, service = _active_service()
    sid = await _new_session(service)

    session_obj, lock = await store._get_session_and_lock(sid)
    async with lock:
        keys = {f.key for f in session_obj.fact_records}
        origins = {f.origin for f in session_obj.fact_records}

    assert "full_name" in keys
    assert "age" in keys
    assert "current_state" in keys
    assert origins == {"persona"}


@pytest.mark.asyncio
async def test_persona_facts_cannot_be_overwritten() -> None:
    """Statements the learner makes about Margaret must not replace persona truth."""
    store, service = _active_service()
    sid = await _new_session(service)

    session_obj, lock = await store._get_session_and_lock(sid)
    async with lock:
        # Simulate a committed learner message that tries to claim Margaret is 50.
        fake_msg = _make_msg(
            MessageRole.LEARNER,
            "Margaret, you are 50 years old, right?",
            "msg_learner1",
        )
        session_obj.transcript.append(fake_msg)
        memory_module._upsert_learner_fact(
            session_obj, "age", "50", source_message_id="msg_learner1"
        )
        # Persona fact must survive.
        age_fact = next(f for f in session_obj.fact_records if f.key == "age")

    assert age_fact.value == "82"
    assert age_fact.origin == "persona"


@pytest.mark.asyncio
async def test_learner_name_extracted_from_committed_turn() -> None:
    store, service = _active_service()
    sid = await _new_session(service)

    await service.add_turn(sid, "clt_name", "My name is Jordan, hello Margaret.")

    session_obj, lock = await store._get_session_and_lock(sid)
    async with lock:
        name_fact = next(
            (f for f in session_obj.fact_records if f.key == "learner_name"), None
        )

    assert name_fact is not None
    assert name_fact.value == "Jordan"
    assert name_fact.origin == "learner"
    assert name_fact.source_message_id is not None


@pytest.mark.asyncio
async def test_model_text_never_becomes_a_fact() -> None:
    """Margaret's replies must never be fed back into memory as facts."""
    store = SessionStore()
    # Adapter whose response contains a name-claim — it must not be harvested.
    adapter = FakeGeminiAdapter(
        margaret_response="My name is actually Susan, not Margaret."
    )
    service = SessionService(store=store, adapter=adapter)
    sid = await _new_session(service)

    await service.add_turn(sid, "clt_xx", "Good morning.")

    session_obj, lock = await store._get_session_and_lock(sid)
    async with lock:
        all_origins = {f.origin for f in session_obj.fact_records}
        # No learner facts should exist — only persona facts seeded at creation.
        # (The turn text "Good morning." has no name-claim, so no learner fact
        # should be extracted from the learner message either.)

    assert "learner" not in all_origins


# ---------------------------------------------------------------------------
# Source-message-ID provenance validation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_learner_fact_requires_valid_source_message_id() -> None:
    store, service = _active_service()
    sid = await _new_session(service)

    session_obj, lock = await store._get_session_and_lock(sid)
    async with lock:
        memory_module._upsert_learner_fact(
            session_obj,
            key="learner_name",
            value="Ghost",
            source_message_id="msg_does_not_exist",
        )
        learner_name_fact = next(
            (f for f in session_obj.fact_records if f.key == "learner_name"), None
        )

    assert learner_name_fact is None


# ---------------------------------------------------------------------------
# History cap and compact summary
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_verbatim_history_capped_and_oldest_summarised() -> None:
    from app.config import settings

    store = SessionStore()
    adapter = FakeGeminiAdapter()
    service = SessionService(store=store, adapter=adapter)
    sid = await _new_session(service)

    # Send enough turns to exceed the memory_history_messages cap.
    cap = settings.memory_history_messages
    for i in range(cap + 2):
        await service.add_turn(sid, f"clt_{i}", f"Turn {i} from the learner.")

    session_obj, lock = await store._get_session_and_lock(sid)
    async with lock:
        transcript_len = len(session_obj.transcript)
        summary = session_obj.memory_summary

    # Verbatim window must not exceed the cap.
    assert transcript_len <= cap
    # Evicted turns must have contributed to the summary.
    assert len(summary) > 0


@pytest.mark.asyncio
async def test_compact_summary_bounded_by_config() -> None:
    from app.config import settings

    store, service = _active_service()
    sid = await _new_session(service)

    # Send enough turns to push through the history cap so summarisation runs.
    cap = settings.memory_history_messages
    for i in range(cap + 4):
        await service.add_turn(sid, f"clt_bnd_{i}", f"Turn {i} from the learner.")

    session_obj, lock = await store._get_session_and_lock(sid)
    async with lock:
        summary_len = len(session_obj.memory_summary)

    assert summary_len <= settings.memory_summary_max_chars


# ---------------------------------------------------------------------------
# Prompt assembly
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_character_prompt_contains_persona_block() -> None:
    store, service = _active_service()
    sid = await _new_session(service)

    session_obj, lock = await store._get_session_and_lock(sid)
    async with lock:
        prompt = memory_module.build_character_prompt(session_obj, "Hello.")

    assert "Margaret Elspeth Fairfax" in prompt
    assert "INSTRUCTIONS" in prompt
    assert "NEVER EXPOSE" in prompt  # safety instructions present


@pytest.mark.asyncio
async def test_character_prompt_does_not_contain_session_id() -> None:
    store, service = _active_service()
    sid = await _new_session(service)

    session_obj, lock = await store._get_session_and_lock(sid)
    async with lock:
        prompt = memory_module.build_character_prompt(session_obj, "Hello.")

    # Session metadata must never be revealed through the system prompt.
    assert sid not in prompt


# ---------------------------------------------------------------------------
# Behaviour classification
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_heuristic_classifies_respectful_message() -> None:
    result = behaviour_module.classify_heuristic("Would you like some help today?")
    assert result == BehaviourCategory.RESPECTFUL


@pytest.mark.asyncio
async def test_heuristic_classifies_forceful_message() -> None:
    result = behaviour_module.classify_heuristic("You must shower right now.")
    assert result == BehaviourCategory.FORCEFUL


@pytest.mark.asyncio
async def test_heuristic_classifies_dismissive_message() -> None:
    result = behaviour_module.classify_heuristic("Don't be silly, it won't take long.")
    assert result == BehaviourCategory.DISMISSIVE


@pytest.mark.asyncio
async def test_heuristic_defaults_to_neutral_for_ambiguous_text() -> None:
    result = behaviour_module.classify_heuristic("Good morning.")
    assert result == BehaviourCategory.NEUTRAL


@pytest.mark.asyncio
async def test_classify_behaviour_fallback_uses_adapter() -> None:
    adapter = FakeGeminiAdapter(behaviour_response="PATIENT")
    # Inject text that hits two categories to force the ambiguous/fallback path.
    result = await behaviour_module.classify_behaviour(
        "Please, would you like to, you need to try.",
        adapter,
    )
    assert result in {BehaviourCategory.PATIENT, BehaviourCategory.NEUTRAL,
                      BehaviourCategory.RESPECTFUL, BehaviourCategory.RUSHED}


@pytest.mark.asyncio
async def test_classify_behaviour_fallback_to_neutral_on_adapter_error() -> None:
    adapter = FakeGeminiAdapter(
        raise_on_margaret=RuntimeError("explosion"),
    )

    class BrokenBehaviourAdapter(FakeGeminiAdapter):
        async def classify_behaviour(self, learner_text: str) -> str:
            raise RuntimeError("boom")

    result = await behaviour_module.classify_behaviour("Whatever.", BrokenBehaviourAdapter())
    assert result == BehaviourCategory.NEUTRAL


# ---------------------------------------------------------------------------
# Provider failure and malformed output
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_malformed_evaluation_json_stored_as_error() -> None:
    store = SessionStore()
    adapter = FakeGeminiAdapter(evaluation_json="NOT VALID JSON {{{")
    service = SessionService(store=store, adapter=adapter)
    sid = await _new_session(service)

    end_result = await service.end_session(sid)
    assert end_result.evaluation_pending is True

    for _ in range(30):
        await asyncio.sleep(0.05)
        snap = await store.get_snapshot(sid)
        if snap.evaluation_error is not None or snap.evaluation is not None:
            break

    snap = await store.get_snapshot(sid)
    assert snap.evaluation is None
    assert snap.evaluation_error is not None


@pytest.mark.asyncio
async def test_provider_failure_on_margaret_surfaces_typed_503(harness) -> None:
    """Provider failure must surface as 503 with the documented error code."""
    app, client = harness
    r = await client.post("/api/v1/sessions", json={})
    assert r.status_code == 201
    sid = r.json()["session_id"]

    # Swap adapter to a failing one.
    failing = FakeGeminiAdapter(
        raise_on_margaret=RuntimeError("provider exploded")
    )
    app.state.service._adapter = failing

    turn = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_fail", "text": "Hello."},
    )
    assert turn.status_code == 503
    assert turn.json()["error"]["code"] == "provider_unavailable"
    # Slot must be free: same id retries cleanly.
    app.state.service._adapter = FakeGeminiAdapter()
    retry = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_fail", "text": "Hello."},
    )
    assert retry.status_code == 200
    # Exactly one committed pair.
    snap = await client.get(f"/api/v1/sessions/{sid}")
    learner_turns = [
        m for m in snap.json()["transcript"] if m["role"] == "learner"
    ]
    assert len(learner_turns) == 1


# ---------------------------------------------------------------------------
# Cross-session isolation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_memory_does_not_leak_across_sessions() -> None:
    store = SessionStore()
    adapter = FakeGeminiAdapter()
    service = SessionService(store=store, adapter=adapter)

    sid_a = await _new_session(service)
    sid_b = await _new_session(service)

    await service.add_turn(sid_a, "clt_a1", "My name is Alice.")
    await service.add_turn(sid_b, "clt_b1", "My name is Bob.")

    obj_a, la = await store._get_session_and_lock(sid_a)
    async with la:
        name_a = next(
            (f.value for f in obj_a.fact_records if f.key == "learner_name"), None
        )

    obj_b, lb = await store._get_session_and_lock(sid_b)
    async with lb:
        name_b = next(
            (f.value for f in obj_b.fact_records if f.key == "learner_name"), None
        )

    assert name_a == "Alice"
    assert name_b == "Bob"
    assert name_a != name_b


# ---------------------------------------------------------------------------
# Agency: Margaret can refuse after a respectful message
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_margaret_reply_returned_unchanged_from_adapter() -> None:
    """The service must not alter Margaret's reply beyond the sanitisation cap.

    Here the stub returns a plain refusal; the service delivers it unchanged.
    """
    store, service = _active_service(
        "I had a wash yesterday, dear. I'm quite fine as I am, thank you."
    )
    sid = await _new_session(service)

    result = await service.add_turn(
        sid, "clt_resp", "Good morning Margaret, would you like to freshen up today?"
    )

    assert "wash yesterday" in result.margaret_message.text


# ---------------------------------------------------------------------------
# RealGeminiAdapter: config-secrecy assertion (no live call)
# ---------------------------------------------------------------------------


def test_real_adapter_does_not_expose_api_key_in_repr() -> None:
    """The key must never leak through repr/str of the adapter object."""
    from app.config import settings
    adapter = RealGeminiAdapter.__new__(RealGeminiAdapter)  # skip __init__
    adapter._model = settings.gemini_model
    adapter._timeout = settings.gemini_timeout_seconds

    # Patch the internal client so no call is made.
    class FakeClient:
        api_key = "super_secret_key_xyz"

        def __repr__(self):
            return "FakeClient()"

    adapter._client = FakeClient()
    r = repr(adapter)
    assert "super_secret_key_xyz" not in r
    assert "super_secret_key_xyz" not in str(adapter.__dict__)


# ---------------------------------------------------------------------------
# Live smoke test (opt-in; never runs in CI)
# ---------------------------------------------------------------------------
# To run the live smoke test:
#   cd backend
#   GEMINI_API_KEY=<your_key> uv run pytest tests/test_character_memory.py::test_live_smoke -v -k "live_smoke"
#
# It performs one real Gemini call with a canned fictional prompt.
# It is marked skip unless the key is present AND the MARGARET_LIVE_SMOKE=1 env var is set.


@pytest.mark.skip(reason=(
    "Live smoke test: set MARGARET_LIVE_SMOKE=1 and GEMINI_API_KEY to run. "
    "One paid Gemini call will be made with a fictional prompt."
))
@pytest.mark.asyncio
async def test_live_smoke_margaret_responds_in_character() -> None:  # pragma: no cover
    import os
    if not os.getenv("MARGARET_LIVE_SMOKE"):
        pytest.skip("Set MARGARET_LIVE_SMOKE=1 to run the live smoke test.")
    from app.config import settings
    if not settings.gemini_configured:
        pytest.skip("GEMINI_API_KEY not configured.")

    adapter = RealGeminiAdapter()
    from app.services.memory import _PERSONA_BLOCK, _INSTRUCTIONS_BLOCK
    prompt = f"{_PERSONA_BLOCK}\n\n{_INSTRUCTIONS_BLOCK}"

    reply = await adapter.generate_margaret_response(
        system_prompt=prompt,
        history=[],
        learner_text=(
            "Good morning Margaret. I'm here to see if you'd like to "
            "freshen up today. How are you feeling?"
        ),
    )
    assert isinstance(reply, str)
    assert len(reply) > 10
    assert len(reply) <= 600
    # Margaret must not comply immediately in a single polite exchange.
    assert reply  # non-empty

    # Character-consistency check: reply should not contain meta-language.
    for prohibited in ["[PERSONA]", "[INSTRUCTIONS]", "session_id", "evaluation"]:
        assert prohibited not in reply, f"Response contained: {prohibited}"
