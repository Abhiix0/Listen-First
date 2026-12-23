"""Session orchestration service.

This module wires together the repository, character profile, Gemini adapter
and domain logic.  It is the only place that holds business rules; the API
layer delegates to it exclusively.

Phase 01 scope
--------------
- create_session: creates a session, appends the scripted opening message,
  returns the initial snapshot.
- get_session: delegates to the repository.
- add_turn: implements the full reservation/commit/discard protocol using the
  FakeGeminiAdapter (Phase 03 wires the real adapter).
- escalate_session: delegates to the repository.
- end_session: marks session COMPLETED; queues a stub evaluation task.

Phase 03 will replace the stub with real Gemini calls.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone

from app.domain.enums import BehaviourCategory, MessageRole, SessionStatus
from app.domain.models import (
    EvaluationResult,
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
    TurnInProgressError,
    ConcurrentTurnConflictError,
    TurnIdConflictError,
)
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
        """Create a session and transition CREATED → ACTIVE with opening message."""
        session = await self._store.create(learner_name, trainer_mode)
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
        """Add a learner turn, generate Margaret's response, commit.

        Implements the full reservation/commit/discard protocol from
        api-contract.md §Synchronisation.
        """
        # Step 1–5: atomic reservation (raises on conflict/not-active).
        await self._store.reserve_turn(session_id, client_turn_id, text)

        # Check for idempotent replay (reserve_turn returned without error
        # because a TurnResult already exists).
        snapshot = await self._store.get_snapshot(session_id)
        # Find the session object directly for cache lookup.
        session_obj, lock = await self._store._get_session_and_lock(session_id)
        async with lock:
            cached = self._store.get_cached_turn(session_obj, client_turn_id)

        if cached is not None:
            # Idempotent replay: return original result.
            trainer_hints = (
                _build_trainer_hints() if snapshot.trainer_mode else None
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

        # Step 6: call adapter (no lock held). STUB adapter in this phase;
        # the real Gemini provider is wired in Phase 04.
        try:
            margaret_text = await self._adapter.generate_margaret_response(
                system_prompt="",  # Phase 04 builds this via memory.py
                history=[],        # Phase 04 builds this from session history
                learner_text=text,
            )
        except Exception as exc:
            # Deterministic failure recovery: release the reservation so the
            # SAME client_turn_id can retry as a fresh logical attempt. A
            # failed turn is never cached, so retry cannot replay an error
            # as if it were a committed turn result.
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
            behaviour=BehaviourCategory.NEUTRAL,  # Phase 03 classifies this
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

        # Step 7: commit under lock; raises SessionNotActiveError if
        # session was escalated/ended while Gemini was running.
        updated = await self._store.commit_turn(session_id, client_turn_id, result)

        trainer_hints = (
            _build_trainer_hints() if updated.trainer_mode else None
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
        """Mark session COMPLETED and trigger async evaluation.

        Returns immediately; evaluation is generated in a background task.
        """
        snapshot = await self._store.end(session_id)

        already_had_evaluation = snapshot.evaluation is not None

        if already_had_evaluation:
            # Idempotent second call: no re-evaluation.
            return EndSessionResponse(snapshot=snapshot, evaluation_pending=False)

        # Trigger async evaluation.
        asyncio.create_task(
            self._run_evaluation(session_id, snapshot)
        )
        return EndSessionResponse(snapshot=snapshot, evaluation_pending=True)

    async def _run_evaluation(
        self,
        session_id: str,
        snapshot: SessionSnapshot,
    ) -> None:
        """Background task: call adapter for evaluation, store result."""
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
                session_escalated=snapshot.status == SessionStatus.ESCALATED
                or snapshot.escalation is not None,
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


def _build_trainer_hints() -> TrainerHints:
    """Return a placeholder TrainerHints object.

    Phase 03 will populate this from real behaviour/safety analysis.
    """
    return TrainerHints(
        margaret_state="NEUTRAL",
        distress_flag=False,
        escalation_recommended=False,
        coaching_note="",
    )


def _parse_evaluation(
    raw_json: str,
    snapshot: SessionSnapshot,
    learner_turns: int,
) -> EvaluationResult:
    """Parse and validate the adapter's evaluation JSON.

    Clamps scores to 0–10.  Removes evidence items whose message_id does not
    exist in the transcript.  On malformed JSON, re-raises so the caller can
    store an evaluation_error.
    """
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

    from datetime import datetime, timezone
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
