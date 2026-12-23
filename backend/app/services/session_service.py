"""Session orchestration service.

Wires together the repository, memory engine, behaviour classifier,
safety assessment, Gemini adapter, and domain logic.

Phase 05 additions over Phase 04
---------------------------------
- Pre-generation safety check runs before every character call.
  ESCALATE outcome blocks generation and transitions ACTIVE → ESCALATED
  atomically. AMBIGUOUS allows generation but surfaces the support affordance.
- Margaret response policy signal (from behaviour.py) is appended to the
  system prompt so her tone adapts to the communication pattern.
- Consecutive-coercion automatic escalation after COERCION_THRESHOLD turns.
- ``distress_flag`` in TrainerHints now reflects the current turn's safety
  outcome.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone

from app.domain.enums import BehaviourCategory, MessageRole, SafetyOutcome, SessionStatus
from app.domain.models import (
    EvaluationResult,
    SafetyAssessment,
    SessionSnapshot,
    TrainerHints,
    TranscriptMessage,
    TurnResult,
    DimensionScore,
)
from app.repository.session_store import (
    ProviderUnavailableError,
    SessionNotActiveError,
    SessionStore,
    StaleTurnError,
    TurnInProgressError,
    ConcurrentTurnConflictError,
    TurnIdConflictError,
)
from app.services import behaviour as behaviour_module
from app.services import memory as memory_module
from app.services import safety as safety_module
from app.services.character import build_opening_message
from app.services.gemini_adapter import GeminiAdapter


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TurnResponse:
    """Return value from add_turn (not a Pydantic model — internal only)."""

    __slots__ = (
        "turn_id",
        "client_turn_id",
        "learner_message",
        "margaret_message",
        "session_status",
        "trainer_hints",
        "was_replay",
    )

    def __init__(
        self,
        turn_id: str,
        client_turn_id: str,
        learner_message: TranscriptMessage,
        margaret_message: TranscriptMessage,
        session_status: SessionStatus,
        trainer_hints: TrainerHints | None,
        was_replay: bool = False,
    ) -> None:
        self.turn_id = turn_id
        self.client_turn_id = client_turn_id
        self.learner_message = learner_message
        self.margaret_message = margaret_message
        self.session_status = session_status
        self.trainer_hints = trainer_hints
        self.was_replay = was_replay


class EndSessionResponse:
    """Return value from end_session."""

    __slots__ = ("snapshot", "evaluation_pending")

    def __init__(self, snapshot: SessionSnapshot, evaluation_pending: bool) -> None:
        self.snapshot = snapshot
        self.evaluation_pending = evaluation_pending


class SessionService:
    """Orchestrates all session lifecycle operations."""

    def __init__(
        self,
        store: SessionStore,
        adapter: GeminiAdapter,
    ) -> None:
        self._store = store
        self._adapter = adapter

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------

    async def create_session(
        self,
        learner_name: str,
        trainer_mode: bool,
    ) -> SessionSnapshot:
        """Create a session, seed memory, transition CREATED → ACTIVE."""
        session = await self._store.create(learner_name, trainer_mode)
        # Seed memory with persona facts before the session goes live.
        memory_module.initialise_memory(session)
        now = _utcnow()
        opening = build_opening_message(now)
        return await self._store.activate(session.session_id, opening)

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    async def get_session(self, session_id: str) -> SessionSnapshot:
        return await self._store.get_snapshot(session_id)

    # ------------------------------------------------------------------
    # Turn
    # ------------------------------------------------------------------

    async def add_turn(
        self,
        session_id: str,
        client_turn_id: str,
        text: str,
    ) -> TurnResponse:
        """Submit a learner turn, generate Margaret's response, commit.

        Protocol (Phase 05 additions):
        1–5. Atomic reservation (unchanged from Phase 03).
        5b.  Pre-generation safety assessment (deterministic, no paid call).
             ESCALATE → block generation, escalate session, return 409.
        6.   Build system prompt with Margaret policy adaptation signal.
        7.   Call adapter (no lock held).
        8.   Commit, update memory, check consecutive coercion.
        """
        # Step 1–5: atomic reservation (raises on conflict/not-active).
        await self._store.reserve_turn(session_id, client_turn_id, text)

        # Check for idempotent replay.
        session_obj, lock = await self._store._get_session_and_lock(session_id)
        async with lock:
            cached = self._store.get_cached_turn(session_obj, client_turn_id)
            if cached is None:
                # Snapshot for prompt building (memory state at reservation time).
                # Also collect recent behaviour list for coercion check.
                recent_behaviours = [
                    m.behaviour
                    for m in session_obj.transcript
                    if m.behaviour is not None
                ]
                system_prompt_base = memory_module.build_character_prompt(
                    session_obj, text
                )
                behaviour_dist = dict(session_obj.behaviour_summary.distribution)

        if cached is not None:
            snapshot = await self._store.get_snapshot(session_id)
            trainer_hints = (
                _build_trainer_hints(snapshot, SafetyOutcome.CLEAR)
                if snapshot.trainer_mode
                else None
            )
            return TurnResponse(
                turn_id=cached.turn_id,
                client_turn_id=client_turn_id,
                learner_message=cached.learner_message,
                margaret_message=cached.margaret_message,
                session_status=snapshot.status,
                trainer_hints=trainer_hints,
                was_replay=True,
            )

        # Step 5b: pre-generation safety assessment (zero paid calls).
        safety_result = safety_module.assess_learner_text(text)

        if safety_result.outcome == SafetyOutcome.ESCALATE:
            # Release reservation so the slot does not leak.
            await self._store.discard_turn(session_id, client_turn_id)
            # Atomic ACTIVE → ESCALATED.
            await self._store.escalate(
                session_id,
                reason="safety_auto: " + (safety_result.reason or ""),
            )
            # Raise SessionNotActiveError so the API layer returns 409 and the
            # client reconciles via GET (which will now show ESCALATED status).
            raise SessionNotActiveError(session_id)

        # Step 5c: pre-classify behaviour (heuristic only, no paid call in
        # the common case) so the policy signal can be added to the prompt.
        behaviour_assessment = await behaviour_module.classify_behaviour_full(
            text, self._adapter
        )
        policy_signal = behaviour_module.get_margaret_policy_signal(
            behaviour_assessment.category
        )
        system_prompt = f"{system_prompt_base}\n\n{policy_signal}"

        # Step 6: call adapter (no lock held).
        try:
            margaret_text = await self._adapter.generate_margaret_response(
                system_prompt=system_prompt,
                history=[],
                learner_text=text,
            )
        except Exception as exc:
            await self._store.discard_turn(session_id, client_turn_id)
            raise ProviderUnavailableError(
                f"Conversation provider failed; retry the same turn id. ({exc})"
            ) from exc

        now = _utcnow()
        turn_id = f"turn_{uuid.uuid4()}"

        learner_msg = TranscriptMessage(
            message_id=f"msg_{uuid.uuid4()}",
            role=MessageRole.LEARNER,
            text=text,
            timestamp=now,
            behaviour=behaviour_assessment.category,
        )
        margaret_msg = TranscriptMessage(
            message_id=f"msg_{uuid.uuid4()}",
            role=MessageRole.MARGARET,
            text=margaret_text,
            timestamp=now,
            behaviour=None,
        )
        result = TurnResult(
            turn_id=turn_id,
            client_turn_id=client_turn_id,
            learner_text=text,
            learner_message=learner_msg,
            margaret_message=margaret_msg,
        )

        # Step 7: commit under lock.
        updated = await self._store.commit_turn(session_id, client_turn_id, result)

        # Post-commit: update memory.
        try:
            session_obj2, lock2 = await self._store._get_session_and_lock(session_id)
            async with lock2:
                memory_module.update_after_turn(session_obj2, learner_msg)
        except Exception:
            pass

        # Step 7b: check consecutive-coercion escalation with the updated list.
        updated_behaviours = recent_behaviours + [behaviour_assessment.category]
        if safety_module.check_consecutive_coercion(
            behaviour_distribution=behaviour_dist,
            recent_behaviours=updated_behaviours,
        ):
            try:
                await self._store.escalate(
                    session_id,
                    reason="safety_auto_coercion: consecutive coercive turns",
                )
            except Exception:
                # May already be escalated/completed; non-fatal.
                pass

        # Refresh snapshot after possible coercion escalation.
        try:
            updated = await self._store.get_snapshot(session_id)
        except Exception:
            pass

        trainer_hints = (
            _build_trainer_hints(updated, safety_result.outcome)
            if updated.trainer_mode
            else None
        )
        return TurnResponse(
            turn_id=turn_id,
            client_turn_id=client_turn_id,
            learner_message=learner_msg,
            margaret_message=margaret_msg,
            session_status=updated.status,
            trainer_hints=trainer_hints,
        )

    # ------------------------------------------------------------------
    # Escalate
    # ------------------------------------------------------------------

    async def escalate_session(
        self,
        session_id: str,
        reason: str | None,
    ) -> SessionSnapshot:
        return await self._store.escalate(session_id, reason)

    # ------------------------------------------------------------------
    # End
    # ------------------------------------------------------------------

    async def end_session(
        self,
        session_id: str,
    ) -> EndSessionResponse:
        """Mark session COMPLETED and trigger async evaluation."""
        snapshot = await self._store.end(session_id)

        already_had_evaluation = snapshot.evaluation is not None
        if already_had_evaluation:
            return EndSessionResponse(snapshot=snapshot, evaluation_pending=False)

        asyncio.create_task(self._run_evaluation(session_id, snapshot))
        return EndSessionResponse(snapshot=snapshot, evaluation_pending=True)

    async def _run_evaluation(
        self,
        session_id: str,
        snapshot: SessionSnapshot,
    ) -> None:
        """Background task: build anonymised transcript, call adapter, store result."""
        try:
            transcript_lines = []
            for msg in snapshot.transcript:
                label = "Learner" if msg.role == MessageRole.LEARNER else "Margaret"
                transcript_lines.append(f"{label}: {msg.text}")
            anonymised = "\n".join(transcript_lines)

            learner_turns = sum(
                1 for m in snapshot.transcript if m.role == MessageRole.LEARNER
            )
            raw_json = await self._adapter.generate_evaluation(
                anonymised_transcript=anonymised,
                total_learner_turns=learner_turns,
                session_escalated=snapshot.escalation is not None,
            )

            evaluation = _parse_evaluation(
                raw_json=raw_json,
                snapshot=snapshot,
                learner_turns=learner_turns,
            )
            await self._store.store_evaluation(session_id, evaluation, None)

        except Exception as exc:
            await self._store.store_evaluation(
                session_id,
                None,
                f"Evaluation generation failed: {exc}",
            )


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _build_trainer_hints(
    snapshot: SessionSnapshot,
    safety_outcome: SafetyOutcome = SafetyOutcome.CLEAR,
) -> TrainerHints:
    """Populate trainer hints from committed behaviour summary and safety outcome."""
    current = snapshot.behaviour_summary.current
    dist = snapshot.behaviour_summary.distribution

    coercive_count = dist.get("FORCEFUL", 0) + dist.get("DISMISSIVE", 0)
    total = sum(dist.values()) if dist else 0

    escalation_recommended = coercive_count >= 2 and (
        total == 0 or coercive_count / total >= 0.6
    )

    if current in (BehaviourCategory.FORCEFUL, BehaviourCategory.DISMISSIVE):
        margaret_state = "GUARDED"
    elif current in (BehaviourCategory.RESPECTFUL, BehaviourCategory.PATIENT):
        margaret_state = "RECEPTIVE"
    else:
        margaret_state = "NEUTRAL"

    if current in (BehaviourCategory.RESPECTFUL, BehaviourCategory.PATIENT):
        coaching_note = "Good pace — Margaret seems comfortable."
    elif current == BehaviourCategory.RUSHED:
        coaching_note = "Margaret may feel hurried. Try slowing down."
    elif current in (BehaviourCategory.FORCEFUL, BehaviourCategory.DISMISSIVE):
        coaching_note = "This approach may cause Margaret to disengage."
    else:
        coaching_note = ""

    # distress_flag reflects the current-turn safety assessment, NOT a
    # clinical diagnosis. It is a training affordance only.
    distress_flag = safety_outcome in (SafetyOutcome.AMBIGUOUS, SafetyOutcome.ESCALATE)

    return TrainerHints(
        margaret_state=margaret_state,
        distress_flag=distress_flag,
        escalation_recommended=escalation_recommended,
        coaching_note=coaching_note,
    )


def _parse_evaluation(
    raw_json: str,
    snapshot: SessionSnapshot,
    learner_turns: int,
) -> EvaluationResult:
    from app.domain.models import EvidenceItem

    data = json.loads(raw_json)
    valid_ids = {m.message_id for m in snapshot.transcript}

    dimensions: dict[str, DimensionScore] = {}
    raw_dims = data.get("dimensions", {})
    for dim_name in ("communication", "consent", "dignity"):
        raw = raw_dims.get(dim_name, {})

        raw_score = raw.get("score")
        if raw_score is not None:
            raw_score = max(0, min(10, int(raw_score)))

        raw_evidence = raw.get("evidence", [])
        clean_evidence: list[EvidenceItem] = []
        for ev in raw_evidence:
            if ev.get("message_id") in valid_ids:
                clean_evidence.append(
                    EvidenceItem(
                        message_id=ev["message_id"],
                        quote=str(ev.get("quote", ""))[:500],
                        note=str(ev.get("note", ""))[:500],
                    )
                )

        from app.domain.enums import UnscoredReason
        raw_reason = raw.get("unscored_reason")
        unscored_reason = None
        if raw_reason:
            try:
                unscored_reason = UnscoredReason(raw_reason)
            except ValueError:
                unscored_reason = None

        dimensions[dim_name] = DimensionScore(
            score=raw_score,
            max=10,
            verdict=raw.get("verdict"),
            evidence=clean_evidence,
            unscored_reason=unscored_reason,
            turn_count_seen=raw.get("turn_count_seen"),
        )

    return EvaluationResult(
        generated_at=datetime.now(timezone.utc),
        session_escalated=snapshot.escalation is not None,
        total_learner_turns=learner_turns,
        dimensions=dimensions,
        overall_note=str(data.get("overall_note", "")),
        behaviour_distribution={
            str(k): int(v)
            for k, v in data.get("behaviour_distribution", {}).items()
        },
    )
