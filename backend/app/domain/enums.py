"""Domain enumerations.

These are the canonical lifecycle and classification values used throughout
the backend.  They are intentionally kept as simple str-enums so they
serialise cleanly to/from JSON without custom validators.
"""

from __future__ import annotations

from enum import Enum


class SessionStatus(str, Enum):
    """Public lifecycle states visible in API responses.

    CREATED is an internal transient state used only during session
    initialisation; it is never returned in an API response.
    """

    CREATED = "CREATED"       # internal only — session being initialised
    ACTIVE = "ACTIVE"         # ready to accept turns
    ESCALATED = "ESCALATED"   # paused; no further roleplay turns accepted
    COMPLETED = "COMPLETED"   # terminal; evaluation available


class MessageRole(str, Enum):
    """Who authored a transcript message."""

    LEARNER = "learner"
    MARGARET = "margaret"


class BehaviourCategory(str, Enum):
    """Per-learner-turn communication quality categories.

    See technical-blueprint.md §7 for definitions and heuristic indicators.
    """

    RESPECTFUL = "RESPECTFUL"
    PATIENT = "PATIENT"
    NEUTRAL = "NEUTRAL"
    RUSHED = "RUSHED"
    FORCEFUL = "FORCEFUL"
    DISMISSIVE = "DISMISSIVE"


class UnscoredReason(str, Enum):
    """Reasons why an evaluation dimension may be unscored."""

    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    LIMITED_OBSERVATIONS = "limited_observations"


class SafetyOutcome(str, Enum):
    """Result of a pre-generation safety assessment.

    CLEAR       — proceed with roleplay generation.
    AMBIGUOUS   — no automatic action; offer the manual support affordance but
                  do not escalate; continue roleplay.
    ESCALATE    — genuine high-confidence learner distress or explicit manual
                  request; transition ACTIVE → ESCALATED before any generation.

    This is a training safeguard classification, not a clinical assessment.
    It explicitly does not cover all forms of distress.
    """

    CLEAR = "CLEAR"
    AMBIGUOUS = "AMBIGUOUS"
    ESCALATE = "ESCALATE"


class ErrorCode(str, Enum):
    """Machine-readable error codes returned in the typed error envelope."""

    # 404
    SESSION_NOT_FOUND = "session_not_found"

    # 409 — session lifecycle
    SESSION_NOT_ACTIVE = "session_not_active"
    SESSION_ALREADY_COMPLETED = "session_already_completed"

    # 409 — turn idempotency / concurrency
    TURN_IN_PROGRESS = "turn_in_progress"
    CONCURRENT_TURN_CONFLICT = "concurrent_turn_conflict"
    TURN_ID_CONFLICT = "turn_id_conflict"

    # 422
    VALIDATION_ERROR = "validation_error"

    # 429 / 503 — capacity and provider availability
    CAPACITY_EXCEEDED = "capacity_exceeded"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
