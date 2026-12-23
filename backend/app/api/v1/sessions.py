"""Session lifecycle endpoints.

POST   /api/v1/sessions
GET    /api/v1/sessions/{session_id}
POST   /api/v1/sessions/{session_id}/turns
POST   /api/v1/sessions/{session_id}/escalate
POST   /api/v1/sessions/{session_id}/end

All errors use the typed envelope from api-contract.md §Conventions.
Request IDs are echoed from the ``X-Request-ID`` header (or generated).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Header, Request, status
from fastapi.responses import JSONResponse

from app.domain.enums import ErrorCode, MessageRole
from app.domain.models import (
    CreateSessionRequest,
    ErrorDetail,
    ErrorResponse,
    EscalateRequest,
    TurnRequest,
)
from app.repository.session_store import (
    CapacityExceededError,
    ConcurrentTurnConflictError,
    ProviderUnavailableError,
    SessionAlreadyCompletedError,
    SessionNotActiveError,
    SessionNotFoundError,
    StaleTurnError,
    TurnIdConflictError,
    TurnInProgressError,
)
from app.services.session_service import SessionService

router = APIRouter()


# ---------------------------------------------------------------------------
# Dependency: request ID
# ---------------------------------------------------------------------------


def _request_id(x_request_id: str = Header(default="")) -> str:
    return x_request_id or f"req_{uuid.uuid4()}"


def _get_service(request: Request) -> SessionService:
    """Extract the SessionService from application state."""
    return request.app.state.service


# ---------------------------------------------------------------------------
# Error helpers
# ---------------------------------------------------------------------------


def _error(
    status_code: int,
    code: ErrorCode | str,
    message: str,
    request_id: str,
) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorDetail(
            code=code if isinstance(code, str) else code.value,
            message=message,
            request_id=request_id,
        )
    )
    return JSONResponse(
        status_code=status_code,
        content=body.model_dump(),
        headers={"X-Request-ID": request_id},
    )


# ---------------------------------------------------------------------------
# POST /sessions
# ---------------------------------------------------------------------------


@router.post(
    "/sessions",
    status_code=status.HTTP_201_CREATED,
    summary="Create a new training session",
)
async def create_session(
    body: CreateSessionRequest,
    service: SessionService = Depends(_get_service),
    request_id: str = Depends(_request_id),
) -> JSONResponse:
    try:
        snapshot = await service.create_session(
            learner_name=body.learner_name,
            trainer_mode=body.trainer_mode,
        )
    except CapacityExceededError:
        return _error(
            429,
            ErrorCode.CAPACITY_EXCEEDED,
            "Session capacity is reached. Try again shortly.",
            request_id,
        )
    except ProviderUnavailableError:
        return _error(
            503,
            ErrorCode.PROVIDER_UNAVAILABLE,
            "The session could not be initialised. Retry shortly.",
            request_id,
        )
    opening = snapshot.transcript[0]
    return JSONResponse(
        status_code=201,
        content={
            "session_id": snapshot.session_id,
            "status": snapshot.status.value,
            "trainer_mode": snapshot.trainer_mode,
            "created_at": _fmt_dt(snapshot.created_at),
            "opening_message": {
                "message_id": opening.message_id,
                "role": opening.role.value,
                "text": opening.text,
                "timestamp": _fmt_dt(opening.timestamp),
                "behaviour": None,
            },
        },
        headers={"X-Request-ID": request_id},
    )


# ---------------------------------------------------------------------------
# GET /sessions/{session_id}
# ---------------------------------------------------------------------------


@router.get(
    "/sessions/{session_id}",
    summary="Get current session state",
)
async def get_session(
    session_id: str,
    service: SessionService = Depends(_get_service),
    request_id: str = Depends(_request_id),
) -> JSONResponse:
    try:
        snapshot = await service.get_session(session_id)
    except SessionNotFoundError:
        return _error(404, ErrorCode.SESSION_NOT_FOUND,
                      f"No session with id '{session_id}' exists.", request_id)

    dist = snapshot.behaviour_summary.distribution
    current = snapshot.behaviour_summary.current

    transcript_data = [
        {
            "message_id": m.message_id,
            "role": m.role.value,
            "text": m.text,
            "timestamp": _fmt_dt(m.timestamp),
            "behaviour": m.behaviour.value if m.behaviour else None,
        }
        for m in snapshot.transcript
    ]

    body: dict = {
        "session_id": snapshot.session_id,
        "status": snapshot.status.value,
        "trainer_mode": snapshot.trainer_mode,
        "created_at": _fmt_dt(snapshot.created_at),
        "last_activity_at": _fmt_dt(snapshot.last_activity_at),
        "turn_count": snapshot.turn_count,
        "behaviour_summary": {
            "current": current.value if current else None,
            "distribution": {k: v for k, v in dist.items()},
        },
        "evaluation": _serialise_evaluation(snapshot.evaluation),
        "evaluation_error": snapshot.evaluation_error,
        "transcript": transcript_data,
    }

    if snapshot.trainer_mode:
        body["trainer_hints"] = {
            "margaret_state": "NEUTRAL",
            "distress_flag": False,
            "escalation_recommended": False,
            "coaching_note": "",
        }

    return JSONResponse(
        content=body,
        headers={"X-Request-ID": request_id},
    )


# ---------------------------------------------------------------------------
# POST /sessions/{session_id}/turns
# ---------------------------------------------------------------------------


@router.post(
    "/sessions/{session_id}/turns",
    summary="Submit a learner turn",
)
async def add_turn(
    session_id: str,
    body: TurnRequest,
    service: SessionService = Depends(_get_service),
    request_id: str = Depends(_request_id),
) -> JSONResponse:
    try:
        result = await service.add_turn(
            session_id=session_id,
            client_turn_id=body.client_turn_id,
            text=body.text,
        )
    except SessionNotFoundError:
        return _error(404, ErrorCode.SESSION_NOT_FOUND,
                      f"No session '{session_id}'.", request_id)
    except SessionNotActiveError:
        return _error(409, ErrorCode.SESSION_NOT_ACTIVE,
                      "Session is not active.", request_id)
    except TurnInProgressError:
        return _error(409, ErrorCode.TURN_IN_PROGRESS,
                      "This turn ID is already being processed.", request_id)
    except ConcurrentTurnConflictError:
        return _error(409, ErrorCode.CONCURRENT_TURN_CONFLICT,
                      "Another turn is in progress. Retry after it completes.",
                      request_id)
    except TurnIdConflictError:
        return _error(409, ErrorCode.TURN_ID_CONFLICT,
                      "This turn ID was already used with different text.",
                      request_id)
    except StaleTurnError:
        # The reservation was released (support/end won the race) and the
        # late provider response was discarded. Reconcile via GET.
        return _error(409, ErrorCode.SESSION_NOT_ACTIVE,
                      "Session state changed while the turn was processing; "
                      "the response was discarded. Reload the session.",
                      request_id)
    except ProviderUnavailableError as exc:
        return _error(
            503,
            ErrorCode.PROVIDER_UNAVAILABLE,
            "The conversation provider failed. Retrying with the same turn "
            "ID is safe and starts a fresh attempt.",
            request_id,
        )

    lm = result.learner_message
    mm = result.margaret_message
    hints = (
        {
            "margaret_state": result.trainer_hints.margaret_state,
            "distress_flag": result.trainer_hints.distress_flag,
            "escalation_recommended": result.trainer_hints.escalation_recommended,
            "coaching_note": result.trainer_hints.coaching_note,
        }
        if result.trainer_hints
        else None
    )

    return JSONResponse(
        content={
            "turn_id": result.turn_id,
            "client_turn_id": result.client_turn_id,
            "learner_message": {
                "message_id": lm.message_id,
                "role": lm.role.value,
                "text": lm.text,
                "timestamp": _fmt_dt(lm.timestamp),
                "behaviour": lm.behaviour.value if lm.behaviour else None,
            },
            "margaret_message": {
                "message_id": mm.message_id,
                "role": mm.role.value,
                "text": mm.text,
                "timestamp": _fmt_dt(mm.timestamp),
                "behaviour": None,
            },
            "session_status": result.session_status.value,
            "trainer_hints": hints,
        },
        headers={"X-Request-ID": request_id},
    )


# ---------------------------------------------------------------------------
# POST /sessions/{session_id}/escalate
# ---------------------------------------------------------------------------


@router.post(
    "/sessions/{session_id}/escalate",
    summary="Escalate a session",
)
async def escalate_session(
    session_id: str,
    body: EscalateRequest = EscalateRequest(),
    service: SessionService = Depends(_get_service),
    request_id: str = Depends(_request_id),
) -> JSONResponse:
    try:
        snapshot = await service.escalate_session(session_id, body.reason)
    except SessionNotFoundError:
        return _error(404, ErrorCode.SESSION_NOT_FOUND,
                      f"No session '{session_id}'.", request_id)
    except SessionAlreadyCompletedError:
        return _error(409, ErrorCode.SESSION_ALREADY_COMPLETED,
                      "Cannot escalate a completed session.", request_id)

    escalated_at = (
        _fmt_dt(snapshot.escalation.escalated_at)
        if snapshot.escalation
        else None
    )
    return JSONResponse(
        content={
            "session_id": snapshot.session_id,
            "status": snapshot.status.value,
            "escalated_at": escalated_at,
            "reason": snapshot.escalation.reason if snapshot.escalation else None,
            "support_message": (
                "Session paused. Please check in with the learner before continuing."
            ),
        },
        headers={"X-Request-ID": request_id},
    )


# ---------------------------------------------------------------------------
# POST /sessions/{session_id}/end
# ---------------------------------------------------------------------------


@router.post(
    "/sessions/{session_id}/end",
    summary="End a session and trigger evaluation",
)
async def end_session(
    session_id: str,
    service: SessionService = Depends(_get_service),
    request_id: str = Depends(_request_id),
) -> JSONResponse:
    try:
        result = await service.end_session(session_id)
    except SessionNotFoundError:
        return _error(404, ErrorCode.SESSION_NOT_FOUND,
                      f"No session '{session_id}'.", request_id)

    return JSONResponse(
        content={
            "session_id": result.snapshot.session_id,
            "status": result.snapshot.status.value,
            "ended_at": _fmt_dt(result.snapshot.last_activity_at),
            "turn_count": result.snapshot.turn_count,
            "evaluation_pending": result.evaluation_pending,
        },
        headers={"X-Request-ID": request_id},
    )


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _fmt_dt(dt) -> str:  # noqa: ANN001
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _serialise_evaluation(ev) -> dict | None:  # noqa: ANN001
    if ev is None:
        return None
    dims = {}
    for name, dim in ev.dimensions.items():
        dims[name] = {
            "score": dim.score,
            "max": dim.max,
            "verdict": dim.verdict,
            "evidence": [
                {
                    "message_id": e.message_id,
                    "quote": e.quote,
                    "note": e.note,
                }
                for e in dim.evidence
            ],
            "unscored_reason": dim.unscored_reason.value
            if dim.unscored_reason
            else None,
            "turn_count_seen": dim.turn_count_seen,
        }
    return {
        "generated_at": _fmt_dt(ev.generated_at),
        "session_escalated": ev.session_escalated,
        "total_learner_turns": ev.total_learner_turns,
        "dimensions": dims,
        "overall_note": ev.overall_note,
        "behaviour_distribution": ev.behaviour_distribution,
    }
