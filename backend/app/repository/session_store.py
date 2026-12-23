"""In-memory session repository.

Design decisions
----------------
- One ``asyncio.Lock`` per session, created at session construction time.
  This lock guards *all* mutations to that session's state.  The global
  ``_store`` dict is only written (insert/delete) under a separate
  ``_global_lock`` that is never held during I/O.

- A soft capacity cap (``MAX_SESSIONS``) is enforced at creation time.
  Idle sessions are expired lazily on each create/lookup call; a background
  task is not needed for a single-worker prototype.

- Callers receive ``SessionSnapshot`` objects — immutable copies — never
  the live ``Session`` object.  This prevents accidental mutation outside
  the lock.

- ``PENDING_SENTINEL`` and turn-cache logic lives in ``Session.turn_cache``
  (see ``domain/models.py``).  The repository exposes atomic methods for
  the full turn reservation protocol described in ``api-contract.md``.

Single-worker caveat
--------------------
All state lives in this process's heap.  A process restart loses every
session.  This is documented in ``technical-blueprint.md §13``.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from app.domain.enums import ErrorCode, SessionStatus
from app.domain.models import (
    MAX_SESSIONS,
    SESSION_IDLE_SECONDS,
    BehaviourCategory,
    BehaviourSummary,
    EscalationMeta,
    EvaluationResult,
    Session,
    SessionSnapshot,
    TurnResult,
    _PENDING_SENTINEL,
)


class SessionNotFoundError(Exception):
    code = ErrorCode.SESSION_NOT_FOUND


class SessionNotActiveError(Exception):
    code = ErrorCode.SESSION_NOT_ACTIVE


class SessionAlreadyCompletedError(Exception):
    code = ErrorCode.SESSION_ALREADY_COMPLETED


class TurnInProgressError(Exception):
    code = ErrorCode.TURN_IN_PROGRESS


class ConcurrentTurnConflictError(Exception):
    code = ErrorCode.CONCURRENT_TURN_CONFLICT


class TurnIdConflictError(Exception):
    code = ErrorCode.TURN_ID_CONFLICT


class CapacityExceededError(Exception):
    """Raised when the soft session cap is reached."""

    code = "capacity_exceeded"


class ProviderUnavailableError(Exception):
    """Raised when the configured conversation provider fails.

    Retryable: the caller may retry with the SAME client_turn_id, which
    starts a fresh attempt (a failed turn is never cached as a result).
    """

    code = "provider_unavailable"


class StaleTurnError(Exception):
    """Raised when a turn's reservation token no longer owns the slot.

    Occurs when escalation/end released the pending slot while the provider
    call was in flight, or when the slot was re-reserved after a failure.
    The late response must be discarded; the client reconciles via GET.
    """

    code = "turn_stale"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_session_id() -> str:
    return f"sess_{uuid.uuid4()}"


class SessionStore:
    """Thread-safe (asyncio) in-memory session repository.

    Intended to be instantiated once and held as application state.
    """

    def __init__(
        self,
        clock: Callable[[], datetime] | None = None,
        id_factory: Callable[[], str] | None = None,
    ) -> None:
        # Injected for testing (deterministic time / IDs).
        self._clock: Callable[[], datetime] = clock or _utcnow
        self._id_factory: Callable[[], str] = id_factory or _new_session_id

        # {session_id: Session}  — only mutated under _global_lock
        self._store: dict[str, Session] = {}
        # {session_id: asyncio.Lock}  — per-session mutation lock
        self._locks: dict[str, asyncio.Lock] = {}
        # Protects _store / _locks dict insertions and deletions only.
        self._global_lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _is_expired(self, session: Session) -> bool:
        elapsed = (self._clock() - session.last_activity_at).total_seconds()
        return elapsed > SESSION_IDLE_SECONDS

    @staticmethod
    def _release_pending(session: Session) -> None:
        """Drop the in-flight turn reservation without touching committed
        replay results (those stay cached for idempotent replays)."""
        if session._pending_client_turn_id is not None:
            pending_id = session._pending_client_turn_id
            if session.turn_cache.get(pending_id) == _PENDING_SENTINEL:
                session.turn_cache.pop(pending_id, None)
            session._pending_client_turn_id = None

    async def _expire_idle(self) -> None:
        """Remove expired sessions.  Called lazily; never during session I/O."""
        async with self._global_lock:
            expired = [
                sid for sid, s in self._store.items() if self._is_expired(s)
            ]
            for sid in expired:
                del self._store[sid]
                self._locks.pop(sid, None)

    async def _get_session_and_lock(
        self, session_id: str
    ) -> tuple[Session, asyncio.Lock]:
        """Return the live Session and its lock, or raise SessionNotFoundError."""
        # Read under global lock to avoid a TOCTOU with expiry/creation.
        async with self._global_lock:
            session = self._store.get(session_id)
            if session is None:
                raise SessionNotFoundError(session_id)
            if self._is_expired(session):
                # Treat expired session as not found (lazy expiry).
                del self._store[session_id]
                self._locks.pop(session_id, None)
                raise SessionNotFoundError(session_id)
            lock = self._locks[session_id]
        return session, lock

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def create(
        self,
        learner_name: str,
        trainer_mode: bool,
    ) -> Session:
        """Create and return a new Session in CREATED status.

        Raises ``CapacityExceededError`` if the soft cap is reached.
        The caller is responsible for transitioning to ACTIVE and appending
        the opening message *before* taking the session live.
        """
        await self._expire_idle()

        async with self._global_lock:
            if len(self._store) >= MAX_SESSIONS:
                raise CapacityExceededError(
                    f"Session cap of {MAX_SESSIONS} reached."
                )
            session_id = self._id_factory()
            now = self._clock()
            session = Session(
                session_id=session_id,
                learner_name=learner_name,
                trainer_mode=trainer_mode,
                created_at=now,
            )
            self._store[session_id] = session
            self._locks[session_id] = asyncio.Lock()
        return session

    async def get_snapshot(self, session_id: str) -> SessionSnapshot:
        """Return an immutable snapshot of the session."""
        session, lock = await self._get_session_and_lock(session_id)
        async with lock:
            return session.snapshot()

    async def activate(
        self,
        session_id: str,
        opening_message: Any,  # TranscriptMessage
    ) -> SessionSnapshot:
        """Transition CREATED → ACTIVE and append the opening message."""
        session, lock = await self._get_session_and_lock(session_id)
        async with lock:
            if session.status != SessionStatus.CREATED:
                # Idempotent — already activated.
                return session.snapshot()
            session.transcript.append(opening_message)
            session.status = SessionStatus.ACTIVE
            session.last_activity_at = self._clock()
            return session.snapshot()

    async def reserve_turn(
        self,
        session_id: str,
        client_turn_id: str,
        text: str,
    ) -> None:
        """Atomically reserve a turn slot under the session lock.

        Protocol (api-contract.md §Synchronisation):
        1. Session must be ACTIVE.
        2. If client_turn_id already in cache as a TurnResult → replay; raise
           nothing (caller checks with get_cached_turn).
        3. If client_turn_id is PENDING → TurnInProgressError.
        4. If a *different* turn is PENDING → ConcurrentTurnConflictError.
        5. If client_turn_id exists as a conflict marker → TurnIdConflictError.
        6. Write PENDING sentinel.
        """
        session, lock = await self._get_session_and_lock(session_id)
        async with lock:
            if session.status != SessionStatus.ACTIVE:
                raise SessionNotActiveError(session_id)

            existing = session.turn_cache.get(client_turn_id)

            if isinstance(existing, TurnResult):
                # Same id already committed — check for payload mismatch.
                if existing.learner_text != text:
                    raise TurnIdConflictError(client_turn_id)
                # Idempotent replay — caller will fetch via get_cached_turn.
                return

            if existing == _PENDING_SENTINEL:
                raise TurnInProgressError(client_turn_id)

            if isinstance(existing, str) and existing.startswith("conflict:"):
                raise TurnIdConflictError(client_turn_id)

            # Check for a *different* in-flight turn.
            if session._pending_client_turn_id is not None:
                raise ConcurrentTurnConflictError(session._pending_client_turn_id)

            # Reserve the slot.
            session.turn_cache[client_turn_id] = _PENDING_SENTINEL
            session._pending_client_turn_id = client_turn_id

    def get_cached_turn(
        self,
        session: Session,
        client_turn_id: str,
    ) -> TurnResult | None:
        """Return cached TurnResult if present, else None.

        Must be called while holding the session lock (or immediately after
        ``reserve_turn`` confirms idempotent replay).
        """
        result = session.turn_cache.get(client_turn_id)
        if isinstance(result, TurnResult):
            return result
        return None

    async def commit_turn(
        self,
        session_id: str,
        client_turn_id: str,
        result: TurnResult,
    ) -> SessionSnapshot:
        """Commit a completed turn result under the session lock.

        Returns the updated snapshot.  If the session is no longer ACTIVE
        (escalated or ended while Gemini was running), raises
        ``SessionNotActiveError`` so the caller can discard the result.
        """
        session, lock = await self._get_session_and_lock(session_id)
        async with lock:
            # State may have changed while the provider call was running.
            if session.status != SessionStatus.ACTIVE:
                # Release the pending marker so the slot doesn't leak.
                session.turn_cache.pop(client_turn_id, None)
                if session._pending_client_turn_id == client_turn_id:
                    session._pending_client_turn_id = None
                raise SessionNotActiveError(session_id)

            # Reservation token recheck: this turn must still own the pending
            # slot. Escalate/end release the slot, so a late response whose
            # token no longer matches is discarded instead of written.
            if (
                session.turn_cache.get(client_turn_id) != _PENDING_SENTINEL
                or session._pending_client_turn_id != client_turn_id
            ):
                raise StaleTurnError(client_turn_id)

            session.transcript.append(result.learner_message)
            session.transcript.append(result.margaret_message)
            session.turn_cache[client_turn_id] = result
            session._pending_client_turn_id = None

            # Update behaviour summary.
            if result.learner_message.behaviour is not None:
                cat = result.learner_message.behaviour
                dist = dict(session.behaviour_summary.distribution)
                dist[cat.value] = dist.get(cat.value, 0) + 1
                session.behaviour_summary = BehaviourSummary(
                    current=cat,
                    distribution=dist,
                )

            session.last_activity_at = self._clock()
            return session.snapshot()

    async def discard_turn(
        self,
        session_id: str,
        client_turn_id: str,
    ) -> None:
        """Release a pending turn slot without committing (e.g. after escalation).

        Safe to call even if the session has already been removed (expired).
        """
        try:
            session, lock = await self._get_session_and_lock(session_id)
        except SessionNotFoundError:
            return
        async with lock:
            session.turn_cache.pop(client_turn_id, None)
            if session._pending_client_turn_id == client_turn_id:
                session._pending_client_turn_id = None

    async def escalate(
        self,
        session_id: str,
        reason: str | None,
    ) -> SessionSnapshot:
        """Transition ACTIVE → ESCALATED atomically.

        Idempotent: already-ESCALATED returns current state unchanged.
        Raises ``SessionAlreadyCompletedError`` if COMPLETED.
        """
        session, lock = await self._get_session_and_lock(session_id)
        async with lock:
            if session.status == SessionStatus.ESCALATED:
                return session.snapshot()
            if session.status == SessionStatus.COMPLETED:
                raise SessionAlreadyCompletedError(session_id)
            # Release any in-flight reservation so a late provider response
            # fails its token recheck and is discarded.
            self._release_pending(session)
            session.status = SessionStatus.ESCALATED
            session.escalation = EscalationMeta(
                escalated_at=self._clock(),
                reason=reason,
            )
            session.last_activity_at = self._clock()
            return session.snapshot()

    async def end(
        self,
        session_id: str,
    ) -> SessionSnapshot:
        """Transition ACTIVE|ESCALATED → COMPLETED.

        Idempotent: already-COMPLETED returns current state unchanged.
        """
        session, lock = await self._get_session_and_lock(session_id)
        async with lock:
            if session.status == SessionStatus.COMPLETED:
                return session.snapshot()
            # Release any in-flight reservation (same rationale as escalate).
            self._release_pending(session)
            session.status = SessionStatus.COMPLETED
            session.last_activity_at = self._clock()
            return session.snapshot()

    async def store_evaluation(
        self,
        session_id: str,
        evaluation: EvaluationResult | None,
        error: str | None,
    ) -> None:
        """Store the evaluation result (or error) after the async task completes.

        Safe to call after a process-triggered async evaluation.
        """
        try:
            session, lock = await self._get_session_and_lock(session_id)
        except SessionNotFoundError:
            return  # Session expired between end and evaluation completing.
        async with lock:
            session.evaluation = evaluation
            session.evaluation_error = error

    async def update_behaviour(
        self,
        session_id: str,
        client_turn_id: str,
        behaviour: BehaviourCategory,
    ) -> None:
        """Backfill behaviour on a committed learner turn.

        Called from the behaviour classifier *after* a turn is committed.
        Only patches the matching message in the transcript; it does not
        alter any other state.
        """
        try:
            session, lock = await self._get_session_and_lock(session_id)
        except SessionNotFoundError:
            return
        async with lock:
            cached = session.turn_cache.get(client_turn_id)
            if not isinstance(cached, TurnResult):
                return
            msg_id = cached.learner_message.message_id
            for i, msg in enumerate(session.transcript):
                if msg.message_id == msg_id:
                    # TranscriptMessage is frozen; replace the entry.
                    session.transcript[i] = msg.model_copy(
                        update={"behaviour": behaviour}
                    )
                    break
            # Update summary distribution.
            dist = dict(session.behaviour_summary.distribution)
            # Remove old value if present.
            old_b = cached.learner_message.behaviour
            if old_b is not None:
                old_key = old_b.value
                if dist.get(old_key, 0) > 0:
                    dist[old_key] -= 1
            dist[behaviour.value] = dist.get(behaviour.value, 0) + 1
            session.behaviour_summary = BehaviourSummary(
                current=behaviour,
                distribution=dist,
            )

    @property
    def session_count(self) -> int:
        """Current number of sessions held in memory (including expired)."""
        return len(self._store)
