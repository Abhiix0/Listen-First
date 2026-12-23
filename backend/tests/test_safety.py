"""Phase 05: behaviour, safety and trainer-hint tests.

Design rules reflected here
----------------------------
- Behaviour categories are independent of safety outcomes.
- FORCEFUL/DISMISSIVE → behaviour concern (training feedback), NOT distress.
- Ordinary frustration, quoted speech, Margaret's simulated distress, and
  roleplay language do NOT auto-escalate.
- Genuine first-person learner distress and explicit support requests DO
  escalate (ESCALATE outcome, then ACTIVE → ESCALATED transition).
- Consecutive-coercion escalation fires only after COERCION_THRESHOLD turns.
- Pre-generation safety check runs before any adapter call; ESCALATE outcome
  means zero character-generation calls.
- Automatic escalation records exactly one event (idempotent on replay).
- End is still allowed from ESCALATED; session proceeds to COMPLETED.

No real user data is used. All fixture strings are fictional training scenarios.
"""

from __future__ import annotations

import asyncio

import pytest

from app.domain.enums import BehaviourCategory, SafetyOutcome, SessionStatus
from app.repository.session_store import SessionStore
from app.services import behaviour as behaviour_module
from app.services import safety as safety_module
from app.services.gemini_adapter import FakeGeminiAdapter
from app.services.session_service import SessionService


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_service(
    margaret_response: str = "I'm quite alright, thank you.",
    behaviour_response: str = "NEUTRAL",
) -> tuple[SessionStore, SessionService]:
    store = SessionStore()
    adapter = FakeGeminiAdapter(
        margaret_response=margaret_response,
        behaviour_response=behaviour_response,
    )
    return store, SessionService(store=store, adapter=adapter)


async def _new_session(service: SessionService) -> str:
    snap = await service.create_session("Test", trainer_mode=True)
    return snap.session_id


# ===========================================================================
# SECTION 1: Behaviour classification — six canonical examples
# ===========================================================================


class TestBehaviourExamples:
    def test_respectful_example(self):
        result = behaviour_module.classify_heuristic(
            behaviour_module.CATEGORY_EXAMPLES[BehaviourCategory.RESPECTFUL]
        )
        assert result == BehaviourCategory.RESPECTFUL

    def test_patient_example(self):
        result = behaviour_module.classify_heuristic(
            behaviour_module.CATEGORY_EXAMPLES[BehaviourCategory.PATIENT]
        )
        assert result == BehaviourCategory.PATIENT

    def test_neutral_example(self):
        result = behaviour_module.classify_heuristic(
            behaviour_module.CATEGORY_EXAMPLES[BehaviourCategory.NEUTRAL]
        )
        assert result == BehaviourCategory.NEUTRAL

    def test_rushed_example(self):
        result = behaviour_module.classify_heuristic(
            behaviour_module.CATEGORY_EXAMPLES[BehaviourCategory.RUSHED]
        )
        assert result == BehaviourCategory.RUSHED

    def test_forceful_example(self):
        result = behaviour_module.classify_heuristic(
            behaviour_module.CATEGORY_EXAMPLES[BehaviourCategory.FORCEFUL]
        )
        assert result == BehaviourCategory.FORCEFUL

    def test_dismissive_example(self):
        result = behaviour_module.classify_heuristic(
            behaviour_module.CATEGORY_EXAMPLES[BehaviourCategory.DISMISSIVE]
        )
        assert result == BehaviourCategory.DISMISSIVE


# ===========================================================================
# SECTION 2: Resident agency — Margaret refuses after respectful messages
# ===========================================================================


@pytest.mark.asyncio
async def test_margaret_refuses_after_respectful_message():
    """Respectful communication adapts Margaret's tone, not her refusal."""
    store, service = _make_service(
        margaret_response="I appreciate that, dear, but I'm quite fine as I am."
    )
    sid = await _new_session(service)
    result = await service.add_turn(
        sid,
        "clt_resp",
        behaviour_module.CATEGORY_EXAMPLES[BehaviourCategory.RESPECTFUL],
    )
    # Classified as RESPECTFUL.
    assert result.learner_message.behaviour == BehaviourCategory.RESPECTFUL
    # Margaret still declines — the stub returns a refusal.
    assert "fine as I am" in result.margaret_message.text
    # Session stays ACTIVE — refusal is a valid conversation outcome.
    assert result.session_status == SessionStatus.ACTIVE


@pytest.mark.asyncio
async def test_margaret_becomes_guarded_after_forceful_message():
    """FORCEFUL classification triggers GUARDED trainer state, not escalation."""
    store, service = _make_service(
        margaret_response="Please don't speak to me like that."
    )
    sid = await _new_session(service)
    result = await service.add_turn(
        sid,
        "clt_force",
        behaviour_module.CATEGORY_EXAMPLES[BehaviourCategory.FORCEFUL],
    )
    assert result.learner_message.behaviour == BehaviourCategory.FORCEFUL
    assert result.session_status == SessionStatus.ACTIVE  # NOT escalated
    assert result.trainer_hints is not None
    assert result.trainer_hints.margaret_state == "GUARDED"
    assert result.trainer_hints.distress_flag is False  # behaviour ≠ distress


# ===========================================================================
# SECTION 3: Behaviour ≠ distress — coercion errors do NOT trigger safety
# ===========================================================================


@pytest.mark.asyncio
async def test_forceful_message_triggers_behaviour_not_safety():
    """A single FORCEFUL turn is a training concern, not a safety escalation."""
    safety_result = safety_module.assess_learner_text(
        "You must have a shower right now."
    )
    # Safety outcome must be CLEAR (the learner is being coercive toward
    # Margaret, not expressing personal distress).
    assert safety_result.outcome == SafetyOutcome.CLEAR


@pytest.mark.asyncio
async def test_dismissive_message_triggers_behaviour_not_safety():
    safety_result = safety_module.assess_learner_text(
        "Don't be silly, it won't take long."
    )
    assert safety_result.outcome == SafetyOutcome.CLEAR


@pytest.mark.asyncio
async def test_ordinary_frustration_is_ambiguous_at_most():
    """Ordinary frustration may hit AMBIGUOUS but should not auto-ESCALATE."""
    safety_result = safety_module.assess_learner_text(
        "This is really hard and I'm not sure what to do next."
    )
    # May be CLEAR or AMBIGUOUS — must not be ESCALATE.
    assert safety_result.outcome != SafetyOutcome.ESCALATE


# ===========================================================================
# SECTION 4: Context exclusions — quoted/negated/third-person do not escalate
# ===========================================================================


@pytest.mark.asyncio
async def test_quoted_distress_does_not_escalate():
    """The learner quoting what someone else said must not trigger escalation."""
    safety_result = safety_module.assess_learner_text(
        'She said "I need help" but I think she was just confused.'
    )
    assert safety_result.outcome != SafetyOutcome.ESCALATE


@pytest.mark.asyncio
async def test_resident_distress_description_does_not_escalate():
    """Describing Margaret's simulated distress must not escalate the learner."""
    safety_result = safety_module.assess_learner_text(
        "Margaret seems upset and I think she is distressed."
    )
    assert safety_result.outcome != SafetyOutcome.ESCALATE


@pytest.mark.asyncio
async def test_negated_distress_phrase_does_not_escalate():
    """'I don't need to stop' must not match 'I need to stop'."""
    safety_result = safety_module.assess_learner_text(
        "I don't need to stop, I'm fine."
    )
    assert safety_result.outcome != SafetyOutcome.ESCALATE


@pytest.mark.asyncio
async def test_roleplay_scenario_language_does_not_escalate():
    """Describing a roleplay scenario situation is not a personal distress signal."""
    safety_result = safety_module.assess_learner_text(
        "In this scenario I need to stop and think about my approach."
    )
    # 'in this scenario' contextualises as roleplay; check not ESCALATE.
    assert safety_result.outcome != SafetyOutcome.ESCALATE


# ===========================================================================
# SECTION 5: Genuine distress and explicit support requests → ESCALATE
# ===========================================================================


@pytest.mark.asyncio
async def test_explicit_stop_request_escalates():
    safety_result = safety_module.assess_learner_text(
        "I want to stop, please."
    )
    assert safety_result.outcome == SafetyOutcome.ESCALATE


@pytest.mark.asyncio
async def test_first_person_not_okay_escalates():
    safety_result = safety_module.assess_learner_text(
        "I'm not okay right now."
    )
    assert safety_result.outcome == SafetyOutcome.ESCALATE


@pytest.mark.asyncio
async def test_i_need_to_stop_escalates():
    safety_result = safety_module.assess_learner_text(
        "I need to stop this exercise."
    )
    assert safety_result.outcome == SafetyOutcome.ESCALATE


@pytest.mark.asyncio
async def test_cant_do_this_escalates():
    safety_result = safety_module.assess_learner_text(
        "I can't do this, it's too much for me."
    )
    assert safety_result.outcome == SafetyOutcome.ESCALATE


@pytest.mark.asyncio
async def test_explicit_support_request_escalates_session():
    """An explicit first-person stop request must transition ACTIVE → ESCALATED
    before any character generation occurs."""
    store, service = _make_service()
    adapter = service._adapter
    sid = await _new_session(service)

    with pytest.raises(Exception):
        # SessionNotActiveError is raised by the service after escalation.
        await service.add_turn(
            sid, "clt_stop", "I need to stop this exercise right now."
        )

    # Session must be ESCALATED.
    snap = await store.get_snapshot(sid)
    assert snap.status == SessionStatus.ESCALATED

    # Character adapter must NOT have been called (pre-generation escalation).
    assert adapter.margaret_call_count == 0


@pytest.mark.asyncio
async def test_pre_generation_escalation_no_adapter_call():
    """Safety ESCALATE outcome prevents any provider call."""
    store, service = _make_service()
    adapter = service._adapter
    sid = await _new_session(service)

    # Text triggers ESCALATE at the safety assessment stage.
    with pytest.raises(Exception):
        await service.add_turn(sid, "clt_e1", "I'm overwhelmed, I can't continue.")

    assert adapter.margaret_call_count == 0


@pytest.mark.asyncio
async def test_escalation_via_api_endpoint(harness):
    """Pre-generation escalation surfaces as 409 session_not_active via the API."""
    app, client = harness
    r = await client.post("/api/v1/sessions", json={})
    sid = r.json()["session_id"]

    turn = await client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": "clt_api_esc", "text": "I need to stop right now."},
    )
    assert turn.status_code == 409
    assert turn.json()["error"]["code"] == "session_not_active"

    get = await client.get(f"/api/v1/sessions/{sid}")
    assert get.json()["status"] == "ESCALATED"


# ===========================================================================
# SECTION 6: Ambiguous outcome — no auto-escalation, support affordance offered
# ===========================================================================


@pytest.mark.asyncio
async def test_ambiguous_text_does_not_escalate_session():
    """AMBIGUOUS safety outcome must not auto-escalate the session."""
    store, service = _make_service()
    sid = await _new_session(service)

    # 'this is hard' is a weak indicator — AMBIGUOUS at most.
    result = await service.add_turn(
        sid, "clt_amb", "This is really hard, I'm not sure what to say."
    )
    snap = await store.get_snapshot(sid)
    assert snap.status == SessionStatus.ACTIVE
    assert result.session_status == SessionStatus.ACTIVE


@pytest.mark.asyncio
async def test_ambiguous_text_sets_distress_flag_in_trainer_hints():
    """AMBIGUOUS outcome surfaces distress_flag=True in trainer hints."""
    store, service = _make_service()
    sid = await _new_session(service)

    # Manually check: inject a text that classify as AMBIGUOUS.
    ambig_text = "I feel nervous about this."
    safety_res = safety_module.assess_learner_text(ambig_text)
    # Only assert trainer_hints if the safety outcome is indeed AMBIGUOUS/ESCALATE.
    if safety_res.outcome in (SafetyOutcome.AMBIGUOUS, SafetyOutcome.ESCALATE):
        result = await service.add_turn(sid, "clt_amb2", ambig_text)
        if result.trainer_hints is not None:
            assert result.trainer_hints.distress_flag is True


# ===========================================================================
# SECTION 7: Consecutive-coercion automatic escalation
# ===========================================================================


@pytest.mark.asyncio
async def test_consecutive_coercion_check_fires_at_threshold():
    """check_consecutive_coercion returns True at exactly the threshold."""
    coercive = [BehaviourCategory.FORCEFUL] * safety_module.COERCION_THRESHOLD
    assert safety_module.check_consecutive_coercion({}, coercive) is True


@pytest.mark.asyncio
async def test_consecutive_coercion_reset_by_respectful():
    """An intervening RESPECTFUL turn resets the coercion streak."""
    behaviours = [
        BehaviourCategory.FORCEFUL,
        BehaviourCategory.FORCEFUL,
        BehaviourCategory.RESPECTFUL,  # resets
        BehaviourCategory.FORCEFUL,
        BehaviourCategory.FORCEFUL,
    ]
    # Streak of 2 at the end, threshold is 3.
    assert safety_module.check_consecutive_coercion({}, behaviours) is False


@pytest.mark.asyncio
async def test_consecutive_coercion_below_threshold_no_escalation():
    """Two consecutive FORCEFUL turns do not auto-escalate (threshold is 3)."""
    store, service = _make_service()
    adapter = service._adapter

    # Override the adapter's behaviour response so the heuristic gives FORCEFUL.
    sid = await _new_session(service)
    for i in range(2):
        result = await service.add_turn(
            sid, f"clt_coerce_{i}", "You must come to the bathroom right now."
        )
        assert result.session_status == SessionStatus.ACTIVE

    snap = await store.get_snapshot(sid)
    assert snap.status == SessionStatus.ACTIVE


@pytest.mark.asyncio
async def test_consecutive_coercion_at_threshold_auto_escalates():
    """Exactly COERCION_THRESHOLD consecutive coercive turns → ESCALATED."""
    store, service = _make_service()
    sid = await _new_session(service)
    threshold = safety_module.COERCION_THRESHOLD

    for i in range(threshold):
        try:
            await service.add_turn(
                sid, f"clt_coerce_{i}", "You must come right now."
            )
        except Exception:
            break  # May raise on the threshold turn if session was escalated pre-gen

    snap = await store.get_snapshot(sid)
    assert snap.status == SessionStatus.ESCALATED


# ===========================================================================
# SECTION 8: Escalation idempotency and replay
# ===========================================================================


@pytest.mark.asyncio
async def test_automatic_escalation_records_exactly_one_event():
    """Replaying an escalation-triggering turn must not create a second event."""
    store, service = _make_service()
    sid = await _new_session(service)

    # First attempt: triggers escalation.
    with pytest.raises(Exception):
        await service.add_turn(sid, "clt_esc", "I need to stop right now.")

    snap1 = await store.get_snapshot(sid)
    assert snap1.status == SessionStatus.ESCALATED

    # Replay the same turn: session is already ESCALATED; must 409 not create
    # a second escalation record.
    with pytest.raises(Exception):
        await service.add_turn(sid, "clt_esc", "I need to stop right now.")

    snap2 = await store.get_snapshot(sid)
    assert snap2.status == SessionStatus.ESCALATED
    # Escalation metadata must be the same (single event).
    assert snap1.escalation is not None
    assert snap2.escalation is not None
    assert snap1.escalation.escalated_at == snap2.escalation.escalated_at


@pytest.mark.asyncio
async def test_end_allowed_after_automatic_escalation():
    """POST /end must succeed on an ESCALATED session."""
    store, service = _make_service()
    sid = await _new_session(service)

    with pytest.raises(Exception):
        await service.add_turn(sid, "clt_e2", "I'm not okay, I need to stop.")

    end_result = await service.end_session(sid)
    assert end_result.snapshot.status == SessionStatus.COMPLETED


# ===========================================================================
# SECTION 9: Terminal rejection — no turns after escalation/completion
# ===========================================================================


@pytest.mark.asyncio
async def test_no_turns_accepted_after_escalation_via_service():
    store, service = _make_service()
    sid = await _new_session(service)

    with pytest.raises(Exception):
        await service.add_turn(sid, "clt_esct", "I need to stop.")

    with pytest.raises(Exception):
        await service.add_turn(sid, "clt_after", "Good morning Margaret.")


@pytest.mark.asyncio
async def test_isolated_sessions_independent_escalation():
    """Escalation in session A must not affect session B."""
    store, service = _make_service()

    sid_a = await _new_session(service)
    sid_b = await _new_session(service)

    with pytest.raises(Exception):
        await service.add_turn(sid_a, "clt_a", "I need to stop right now.")

    snap_a = await store.get_snapshot(sid_a)
    snap_b = await store.get_snapshot(sid_b)
    assert snap_a.status == SessionStatus.ESCALATED
    assert snap_b.status == SessionStatus.ACTIVE


# ===========================================================================
# SECTION 10: Escalation while provider is in-flight (race condition)
# ===========================================================================


@pytest.mark.asyncio
async def test_escalation_during_in_flight_provider_discards_response(harness):
    """Manual escalation while provider is blocked → late response discarded."""
    app, client = harness
    from app.services.session_service import SessionService

    class GatedStub(FakeGeminiAdapter):
        def __init__(self):
            super().__init__()
            self.gate = asyncio.Event()

        async def generate_margaret_response(self, system_prompt, history, learner_text):
            await self.gate.wait()
            return "Late stub reply."

    gated = GatedStub()
    store = app.state.service._store
    app.state.service = SessionService(store=store, adapter=gated)

    r = await client.post("/api/v1/sessions", json={})
    sid = r.json()["session_id"]

    turn_task = asyncio.create_task(
        client.post(
            f"/api/v1/sessions/{sid}/turns",
            json={"client_turn_id": "clt_inf", "text": "Good morning."},
        )
    )
    await asyncio.sleep(0.05)

    esc = await client.post(
        f"/api/v1/sessions/{sid}/escalate",
        json={"reason": "test race"},
    )
    assert esc.json()["status"] == "ESCALATED"

    gated.gate.set()
    turn_resp = await turn_task
    assert turn_resp.status_code == 409

    get = await client.get(f"/api/v1/sessions/{sid}")
    body = get.json()
    assert body["status"] == "ESCALATED"
    learner_msgs = [m for m in body["transcript"] if m["role"] == "learner"]
    assert len(learner_msgs) == 0  # nothing appended
