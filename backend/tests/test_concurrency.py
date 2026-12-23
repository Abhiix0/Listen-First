"""Concurrency tests for repository turn reservations.

These exercise the atomic reservation protocol with genuinely concurrent
coroutines, complementing the sequential idempotency tests.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest

from app.repository.session_store import (
    ConcurrentTurnConflictError,
    SessionStore,
    TurnInProgressError,
)
from app.services.character import build_opening_message


async def _active_session(store: SessionStore) -> str:
    session = await store.create("Test", False)
    opening = build_opening_message(datetime.now(timezone.utc))
    await store.activate(session.session_id, opening)
    return session.session_id


@pytest.mark.asyncio
async def test_concurrent_same_id_exactly_one_winner(store) -> None:
    """Many coroutines reserve the SAME client_turn_id concurrently.

    Exactly one must succeed; every other must observe TurnInProgressError.
    """
    sid = await _active_session(store)

    outcomes = await asyncio.gather(
        *(
            store.reserve_turn(sid, "clt_race", "Hello.")
            for _ in range(8)
        ),
        return_exceptions=True,
    )

    successes = [o for o in outcomes if not isinstance(o, BaseException)]
    in_progress = [
        o for o in outcomes if isinstance(o, TurnInProgressError)
    ]

    assert len(successes) == 1
    assert len(in_progress) == 7
    assert len(outcomes) == 8


@pytest.mark.asyncio
async def test_concurrent_distinct_ids_single_slot(store) -> None:
    """Many DIFFERENT client_turn_ids race for the one pending slot.

    One wins; the rest raise ConcurrentTurnConflictError (a retryable
    conflict), never a silent success that would double-book the session.
    """
    sid = await _active_session(store)

    outcomes = await asyncio.gather(
        *(
            store.reserve_turn(sid, f"clt_distinct_{i}", "Hello.")
            for i in range(6)
        ),
        return_exceptions=True,
    )

    successes = [o for o in outcomes if not isinstance(o, BaseException)]
    conflicts = [
        o for o in outcomes if isinstance(o, ConcurrentTurnConflictError)
    ]

    assert len(successes) == 1
    assert len(conflicts) == 5


@pytest.mark.asyncio
async def test_slot_frees_after_discard(store) -> None:
    """After discard_turn, a new reservation is accepted again."""
    sid = await _active_session(store)

    await store.reserve_turn(sid, "clt_first", "Hello.")
    await store.discard_turn(sid, "clt_first")

    # Same id can now be reserved again (no TurnInProgressError).
    await store.reserve_turn(sid, "clt_first", "Hello.")


@pytest.mark.asyncio
async def test_commit_turn_releases_slot(store) -> None:
    """After commit_turn, another turn can reserve the slot."""
    from app.domain.enums import MessageRole
    from app.domain.models import TranscriptMessage, TurnResult

    sid = await _active_session(store)

    await store.reserve_turn(sid, "clt_a", "Hello A.")

    now = datetime.now(timezone.utc)
    learner = TranscriptMessage(
        message_id="msg_l1", role=MessageRole.LEARNER,
        text="Hello A.", timestamp=now,
    )
    margaret = TranscriptMessage(
        message_id="msg_m1", role=MessageRole.MARGARET,
        text="Fine, thanks.", timestamp=now,
    )
    await store.commit_turn(
        sid,
        "clt_a",
        TurnResult(
            turn_id="turn_1",
            client_turn_id="clt_a",
            learner_text="Hello A.",
            learner_message=learner,
            margaret_message=margaret,
        ),
    )

    # Slot must be free for a different turn id now.
    await store.reserve_turn(sid, "clt_b", "Hello B.")


@pytest.mark.asyncio
async def test_terminal_state_invariants_after_end(store) -> None:
    """A COMPLETED session rejects further reservations and escalation."""
    from app.repository.session_store import (
        SessionAlreadyCompletedError,
        SessionNotActiveError,
    )

    sid = await _active_session(store)
    await store.end(sid)

    with pytest.raises(SessionNotActiveError):
        await store.reserve_turn(sid, "clt_after_end", "Hi.")
    with pytest.raises(SessionAlreadyCompletedError):
        await store.escalate(sid, "too late")


@pytest.mark.asyncio
async def test_missing_session_operations_raise(store) -> None:
    """Every mutating entry point reports a missing session uniformly."""
    from app.repository.session_store import SessionNotFoundError

    with pytest.raises(SessionNotFoundError):
        await store.get_snapshot("sess_missing")
    with pytest.raises(SessionNotFoundError):
        await store.reserve_turn("sess_missing", "clt_x", "Hi.")
    with pytest.raises(SessionNotFoundError):
        await store.escalate("sess_missing", None)
    with pytest.raises(SessionNotFoundError):
        await store.end("sess_missing")
