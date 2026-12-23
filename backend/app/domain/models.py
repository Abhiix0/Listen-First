"""Domain models for the MARGARET backend.

All models use Pydantic v2.  UTC timestamps are represented as
``datetime`` objects with ``tzinfo=timezone.utc``; they serialise to
ISO 8601 strings ending in ``Z`` via the ``model_config`` settings.

ID conventions
--------------
- session_id  : ``sess_<uuid4>``  (opaque, stable for session lifetime)
- message_id  : ``msg_<uuid4>``   (opaque, stable per message)
- turn_id     : ``turn_<uuid4>``  (server-assigned per turn attempt)
- client_turn_id : caller-supplied, ≤ 64 chars (idempotency key)

Internal vs. public models
---------------------------
``Session`` is the authoritative in-memory record held by the repository.
``SessionSnapshot`` is a safe, immutable copy exposed to callers; it
contains no asyncio primitives and can be freely serialised.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator

from app.domain.enums import (
    BehaviourCategory,
    MessageRole,
    SafetyOutcome,
    SessionStatus,
    UnscoredReason,
)

# ---------------------------------------------------------------------------
# Bounded field constants (see api-contract.md)
# ---------------------------------------------------------------------------

MAX_LEARNER_TEXT = 2_000       # characters
MAX_CLIENT_TURN_ID = 64        # characters
MAX_LEARNER_NAME = 100         # characters
MAX_ESCALATION_REASON = 500    # characters
MAX_HISTORY_TURNS = 20         # verbatim messages kept in context
MAX_STRUCTURED_FACTS = 20      # key-value pairs in system prompt
MAX_SESSIONS = 100             # soft cap; in-memory prototype limit
SESSION_IDLE_SECONDS = 7_200   # 2 hours

# ---------------------------------------------------------------------------
# Shared config
# ---------------------------------------------------------------------------

_UTC_MODEL_CONFIG = ConfigDict(
    frozen=True,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_uuid(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4()}"


# ---------------------------------------------------------------------------
# Transcript / message models
# ---------------------------------------------------------------------------


class TranscriptMessage(BaseModel):
    """A single entry in the conversation transcript."""

    model_config = _UTC_MODEL_CONFIG

    message_id: str = Field(description="Opaque stable ID for this message.")
    role: MessageRole
    text: str
    timestamp: datetime
    behaviour: BehaviourCategory | None = None
    """Populated only for learner messages."""


# ---------------------------------------------------------------------------
# Evaluation models
# ---------------------------------------------------------------------------


class EvidenceItem(BaseModel):
    """A single quote from the transcript supporting an evaluation score."""

    model_config = _UTC_MODEL_CONFIG

    message_id: str
    quote: str = Field(max_length=500)
    note: str = Field(max_length=500)


class DimensionScore(BaseModel):
    """Score and evidence for one evaluation dimension."""

    model_config = _UTC_MODEL_CONFIG

    score: int | None = Field(None, ge=0, le=10)
    max: int = 10
    verdict: str | None = None
    evidence: list[EvidenceItem] = Field(default_factory=list)
    unscored_reason: UnscoredReason | None = None
    turn_count_seen: int | None = None


class EvaluationResult(BaseModel):
    """Full evaluation produced after a session ends."""

    model_config = _UTC_MODEL_CONFIG

    generated_at: datetime
    session_escalated: bool
    total_learner_turns: int
    dimensions: dict[str, DimensionScore]
    overall_note: str
    behaviour_distribution: dict[str, int] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Turn reservation primitives
# ---------------------------------------------------------------------------

_PENDING_SENTINEL = "__pending__"
"""Marker value stored in the turn cache while a Gemini call is in-flight."""


class TurnResult(BaseModel):
    """Cached result for a completed turn (idempotency store)."""

    model_config = _UTC_MODEL_CONFIG

    turn_id: str
    client_turn_id: str
    learner_text: str
    """Stored to detect payload-mismatch replays."""
    learner_message: TranscriptMessage
    margaret_message: TranscriptMessage


# ---------------------------------------------------------------------------
# Trainer hints
# ---------------------------------------------------------------------------


class TrainerHints(BaseModel):
    """Real-time coaching data returned only when trainer_mode is True."""

    model_config = _UTC_MODEL_CONFIG

    margaret_state: str = "NEUTRAL"
    distress_flag: bool = False
    escalation_recommended: bool = False
    coaching_note: str = ""


# ---------------------------------------------------------------------------
# Memory: provenance-aware structured facts
# ---------------------------------------------------------------------------


class FactRecord(BaseModel):
    """One structured memory entry with explicit provenance.

    ``origin`` distinguishes fixed persona truth ("persona") from something a
    learner stated about themselves in this session ("learner"). Facts about
    Margaret are persona-sourced only: statements made by the learner about
    Margaret never become resident facts, and model-generated text is never
    harvested into memory at all.
    """

    model_config = _UTC_MODEL_CONFIG

    key: str = Field(min_length=1, max_length=64)
    value: str = Field(min_length=1, max_length=200)
    origin: str  # "persona" | "learner"
    source_message_id: str | None = None  # None only for persona facts


class SafetyAssessment(BaseModel):
    """Result of the pre-generation safety assessment for one learner turn."""

    model_config = _UTC_MODEL_CONFIG

    outcome: SafetyOutcome
    reason: str | None = None
    """Brief, non-judgmental rationale stored internally only. Never returned
    to clients as it may contain sensitive interpretations."""
    source_message_id: str | None = None
    """ID of the learner message that triggered this assessment, once committed."""


# ---------------------------------------------------------------------------
# TrainerHints
# ---------------------------------------------------------------------------


class BehaviourSummary(BaseModel):
    """Aggregated behaviour stats for GET /sessions/{id}."""

    model_config = _UTC_MODEL_CONFIG

    current: BehaviourCategory | None = None
    distribution: dict[str, int] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Escalation metadata
# ---------------------------------------------------------------------------


class EscalationMeta(BaseModel):
    """Stored when a session is escalated."""

    model_config = _UTC_MODEL_CONFIG

    escalated_at: datetime
    reason: str | None


# ---------------------------------------------------------------------------
# Internal mutable Session record (held by SessionStore)
# ---------------------------------------------------------------------------


class Session:
    """Mutable in-memory session record.

    This is NOT a Pydantic model; it holds asyncio primitives and mutable
    state.  Callers receive a ``SessionSnapshot`` copy, never this object.
    """

    __slots__ = (
        "session_id",
        "status",
        "learner_name",
        "trainer_mode",
        "created_at",
        "last_activity_at",
        "transcript",
        "turn_cache",
        "behaviour_summary",
        "escalation",
        "evaluation",
        "evaluation_error",
        "fact_records",
        "memory_summary",
        "_pending_client_turn_id",
    )

    def __init__(
        self,
        session_id: str,
        learner_name: str,
        trainer_mode: bool,
        created_at: datetime,
    ) -> None:
        self.session_id = session_id
        self.status: SessionStatus = SessionStatus.CREATED
        self.learner_name = learner_name
        self.trainer_mode = trainer_mode
        self.created_at: datetime = created_at
        self.last_activity_at: datetime = created_at
        self.transcript: list[TranscriptMessage] = []
        # {client_turn_id: TurnResult | _PENDING_SENTINEL | "conflict:<text_hash>"}
        self.turn_cache: dict[str, Any] = {}
        self.behaviour_summary = BehaviourSummary()
        self.escalation: EscalationMeta | None = None
        self.evaluation: EvaluationResult | None = None
        self.evaluation_error: str | None = None
        self.fact_records: list["FactRecord"] = []
        self.memory_summary: str = ""
        self._pending_client_turn_id: str | None = None

    def snapshot(self) -> "SessionSnapshot":
        """Return an immutable copy safe to pass outside the repository."""
        return SessionSnapshot(
            session_id=self.session_id,
            status=self.status,
            learner_name=self.learner_name,
            trainer_mode=self.trainer_mode,
            created_at=self.created_at,
            last_activity_at=self.last_activity_at,
            transcript=list(self.transcript),
            behaviour_summary=self.behaviour_summary,
            escalation=self.escalation,
            evaluation=self.evaluation,
            evaluation_error=self.evaluation_error,
        )


# ---------------------------------------------------------------------------
# Public immutable snapshot
# ---------------------------------------------------------------------------


class SessionSnapshot(BaseModel):
    """Immutable view of a session, safe to return to API callers."""

    model_config = _UTC_MODEL_CONFIG

    session_id: str
    status: SessionStatus
    learner_name: str
    trainer_mode: bool
    created_at: datetime
    last_activity_at: datetime
    transcript: list[TranscriptMessage]
    behaviour_summary: BehaviourSummary
    escalation: EscalationMeta | None = None
    evaluation: EvaluationResult | None = None
    evaluation_error: str | None = None

    @property
    def turn_count(self) -> int:
        """Number of learner turns recorded."""
        return sum(1 for m in self.transcript if m.role == MessageRole.LEARNER)


# ---------------------------------------------------------------------------
# Request / response DTOs (HTTP layer)
# ---------------------------------------------------------------------------


class CreateSessionRequest(BaseModel):
    """Body for POST /api/v1/sessions."""

    learner_name: str = Field(default="Learner", max_length=MAX_LEARNER_NAME)
    trainer_mode: bool = False

    @field_validator("learner_name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        stripped = v.strip()
        return stripped if stripped else "Learner"


class TurnRequest(BaseModel):
    """Body for POST /api/v1/sessions/{id}/turns."""

    client_turn_id: str = Field(min_length=1, max_length=MAX_CLIENT_TURN_ID)
    text: str = Field(min_length=1, max_length=MAX_LEARNER_TEXT)

    @field_validator("text")
    @classmethod
    def strip_text(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("text must not be empty after stripping whitespace")
        return stripped


class EscalateRequest(BaseModel):
    """Body for POST /api/v1/sessions/{id}/escalate."""

    reason: str | None = Field(default=None, max_length=MAX_ESCALATION_REASON)


class ErrorDetail(BaseModel):
    """Standard error envelope (api-contract.md §Conventions)."""

    model_config = ConfigDict(frozen=True)

    code: str
    message: str
    request_id: str


class ErrorResponse(BaseModel):
    """Outer wrapper matching the contract's ``{"error": {...}}`` shape."""

    model_config = ConfigDict(frozen=True)

    error: ErrorDetail
