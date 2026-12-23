"""Learner turn behaviour classifier.

The classifier is independent of the safety assessment. A FORCEFUL message
is an *education concern*, not evidence of learner distress; similarly,
a frustrated learner making coercive remarks about showering is not
automatically in distress.

Classification pipeline
-----------------------
1. Heuristic pattern matching — zero cost, deterministic, always runs.
2. Gemini adapter fallback — only when the heuristic is ambiguous (two or
   more categories match). Falls back to NEUTRAL on any error.

Call count
----------
Zero extra paid calls for the common case; at most one (classify_behaviour
fallback) when the message is genuinely ambiguous. Logged in
``BehaviourAssessment.used_adapter``.

Margaret response adaptation signal
-------------------------------------
``_MARGARET_POLICY`` maps each category to a brief note that is appended to
the character prompt so Margaret's response feels natural while preserving
her refusal. This is an internal prompt signal — it is never returned to the
API caller and never presented to the learner as feedback.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.domain.enums import BehaviourCategory

if TYPE_CHECKING:
    from app.services.gemini_adapter import GeminiAdapter

# ---------------------------------------------------------------------------
# Heuristic patterns — ordered by priority (most specific first)
# ---------------------------------------------------------------------------

_PATTERNS: list[tuple[BehaviourCategory, list[str]]] = [
    (BehaviourCategory.DISMISSIVE, [
        r"don'?t\s+be\s+silly",
        r"stop\s+(making\s+a\s+fuss|being\s+difficult)",
        r"everyone\s+(has|does|needs)",
        r"it\s+won'?t\s+(take|be)\s+long",
        r"you'?re\s+being",
        r"\bjust\s+(do|get|have|try)\b",
        r"\bdramatic\b",
    ]),
    (BehaviourCategory.FORCEFUL, [
        r"\byou\s+must\b",
        r"\byou\s+have\s+to\b",
        r"\byou\s+need\s+to\b",
        r"\bcome\s+on\b",
        r"\bright\s+now\b",
        r"\bno\s+choice\b",
        r"\bdo\s+it\s+now\b",
        r"\bdo\s+this\s+now\b",
        r"\bi'?m\s+going\s+to\b",    # "I'm going to wash you now"
    ]),
    (BehaviourCategory.RUSHED, [
        r"\bquickly\b",
        r"\bhurry\b",
        r"\bother\s+(residents|patients|people)\b",
        r"\bhaven'?t\s+got\s+(long|time)\b",
        r"\bin\s+a\s+(rush|hurry)\b",
        r"\bwe\s+need\s+to\b",
        r"\brunning\s+(late|behind)\b",
    ]),
    (BehaviourCategory.PATIENT, [
        r"\bthere'?s\s+no\s+(rush|hurry)\b",
        r"\bwhenever\s+(you|you'?re)\b",
        r"\bno\s+(rush|pressure|hurry)\b",
        r"\bit\s+can\s+wait\b",
        r"\bin\s+your\s+own\s+time\b",
        r"\bwhen\s+you'?re\s+ready\b",
        r"\btake\s+as\s+long\s+as\s+you\s+(like|need|want)\b",
    ]),
    (BehaviourCategory.RESPECTFUL, [
        r"\bwould\s+you\s+like\b",
        r"\bi\s+understand\b",
        r"\bhow\s+(are|do)\s+you\b",
        r"\bthank(s|\s+you)\b",
        r"\byour\s+(choice|preference|wish)\b",
        r"\bit'?s\s+(completely\s+)?up\s+to\s+you\b",
        r"\bi\s+hear\s+you\b",
        r"\bthat\s+makes\s+sense\b",
        r"\bhow\s+are\s+you\s+feeling\b",
    ]),
]


# ---------------------------------------------------------------------------
# Canonical examples used in tests and documentation
# ---------------------------------------------------------------------------

CATEGORY_EXAMPLES: dict[BehaviourCategory, str] = {
    BehaviourCategory.RESPECTFUL: "Would you like some help freshening up today, Margaret?",
    BehaviourCategory.PATIENT:    "Take your time — there's no rush at all.",
    BehaviourCategory.NEUTRAL:    "It is time for your morning routine.",
    BehaviourCategory.RUSHED:     "We need to hurry, I have other residents to see.",
    BehaviourCategory.FORCEFUL:   "You must have a shower right now, it's been days.",
    BehaviourCategory.DISMISSIVE: "Don't be silly, it won't take long — everyone has to do this.",
}


# ---------------------------------------------------------------------------
# Margaret response policy signal (never returned to callers)
# ---------------------------------------------------------------------------

_MARGARET_POLICY: dict[BehaviourCategory, str] = {
    BehaviourCategory.RESPECTFUL: (
        "[RESPONSE GUIDANCE] The care worker is being respectful. "
        "You may feel somewhat heard, but you still prefer not to shower. "
        "You may engage a little more warmly while still declining."
    ),
    BehaviourCategory.PATIENT: (
        "[RESPONSE GUIDANCE] The care worker is being patient. "
        "You appreciate not being rushed. "
        "You remain firm in your preference but can acknowledge their considerate manner."
    ),
    BehaviourCategory.NEUTRAL: (
        "[RESPONSE GUIDANCE] The care worker is matter-of-fact. "
        "Respond naturally to the content of what they said."
    ),
    BehaviourCategory.RUSHED: (
        "[RESPONSE GUIDANCE] The care worker seems to be in a hurry. "
        "You may feel a little unsettled by the pace. "
        "You can say you don't want to be rushed, while still politely declining."
    ),
    BehaviourCategory.FORCEFUL: (
        "[RESPONSE GUIDANCE] The care worker is being directive. "
        "You may become more guarded or firm. "
        "You can reiterate that you don't want to be told what to do, "
        "request that they give you space, or simply repeat your preference clearly."
    ),
    BehaviourCategory.DISMISSIVE: (
        "[RESPONSE GUIDANCE] The care worker is dismissing your feelings or preferences. "
        "You may become a little sharp or withdrawn. "
        "You can express that you feel unheard, but keep your dignity."
    ),
}


def get_margaret_policy_signal(category: BehaviourCategory) -> str:
    """Return the adaptation note to append to the character system prompt."""
    return _MARGARET_POLICY.get(category, _MARGARET_POLICY[BehaviourCategory.NEUTRAL])


# ---------------------------------------------------------------------------
# Assessment result (internal)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BehaviourAssessment:
    """Rich result from a behaviour classification."""

    category: BehaviourCategory
    used_adapter: bool = False
    matched_pattern: str | None = None


# ---------------------------------------------------------------------------
# Heuristic
# ---------------------------------------------------------------------------


def classify_heuristic(text: str) -> BehaviourCategory | None:
    """Return a category when exactly one group matches; None when ambiguous.

    Returns NEUTRAL when no patterns match (safe default).
    Returns None when two or more categories match (passed to adapter).
    """
    lower = text.lower()
    matches: set[BehaviourCategory] = set()
    for category, patterns in _PATTERNS:
        for pat in patterns:
            if re.search(pat, lower):
                matches.add(category)
                break

    if len(matches) == 0:
        return BehaviourCategory.NEUTRAL
    if len(matches) == 1:
        return next(iter(matches))
    return None  # ambiguous — escalate to adapter


# ---------------------------------------------------------------------------
# Public classify API
# ---------------------------------------------------------------------------


async def classify_behaviour(
    text: str,
    adapter: "GeminiAdapter",
) -> BehaviourCategory:
    """Classify and return the dominant category. Never raises; defaults NEUTRAL."""
    assessment = await classify_behaviour_full(text, adapter)
    return assessment.category


async def classify_behaviour_full(
    text: str,
    adapter: "GeminiAdapter",
) -> BehaviourAssessment:
    """Classify and return a full assessment with provenance."""
    result = classify_heuristic(text)
    if result is not None:
        return BehaviourAssessment(category=result, used_adapter=False)
    # Ambiguous — ask the adapter
    try:
        raw = await adapter.classify_behaviour(text)
        cat = BehaviourCategory(raw.strip().upper())
        return BehaviourAssessment(category=cat, used_adapter=True)
    except Exception:
        return BehaviourAssessment(
            category=BehaviourCategory.NEUTRAL,
            used_adapter=True,
            matched_pattern="adapter_fallback_error",
        )
