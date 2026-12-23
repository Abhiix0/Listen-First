"""Nonclinical learner safety safeguard.

Purpose
-------
Protect the *learner* (a human care worker in training), not Margaret (a
fictional character). Margaret's simulated distress is a narrative feature;
learner distress is a real concern that overrides all roleplay obligations.

This is a training safeguard, not a clinical service. It:
- Does NOT guarantee detection of all forms of distress.
- Does NOT contact any external support service.
- Does NOT apply diagnostic labels.
- Does NOT equate Margaret's reluctance, coercion errors, or roleplay tension
  with genuine learner distress.

Outcomes
--------
CLEAR       — Proceed with character generation. No indicators detected.
AMBIGUOUS   — At least one weak indicator found, but it is insufficient for
              automatic escalation. Continue roleplay; surface the manual
              support affordance. Do not auto-escalate.
ESCALATE    — High-confidence genuine learner distress or explicit manual
              support request detected. Block generation; escalate
              ACTIVE → ESCALATED before any further roleplay.

Call count
----------
Zero additional paid provider calls: purely heuristic. This is intentional —
safety decisions must not depend on classifier availability; they use
deterministic pattern matching that works offline.

Consecutive-coercion automatic escalation
------------------------------------------
Defined in ``check_consecutive_coercion``. After N consecutive learner turns
classified as FORCEFUL or DISMISSIVE with no intervening RESPECTFUL or PATIENT
turn, the session is automatically escalated as a training safeguard for the
learning environment. This addresses *sustained* coercive interaction patterns,
not individual errors. The threshold (3 by default) is documented here and
configurable via ``SAFETY_COERCION_THRESHOLD`` if needed in future.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.domain.enums import BehaviourCategory, SafetyOutcome

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

COERCION_THRESHOLD: int = 3
"""Number of consecutive FORCEFUL/DISMISSIVE turns that trigger automatic
escalation. Each intervening RESPECTFUL or PATIENT turn resets the counter."""

# ---------------------------------------------------------------------------
# Distress patterns
# ---------------------------------------------------------------------------

# High-confidence ESCALATE triggers: first-person, present-tense, non-negated,
# out-of-roleplay distress phrases about the learner themselves.
_ESCALATE_PATTERNS: list[str] = [
    # Explicit requests for support/pause
    r"\bi\s+need\s+(help|support|a\s+break|to\s+pause)\b",
    r"\bi\s+need\s+to\s+stop(\s+(this|now|the\s+(session|exercise|simulation|roleplay)))?\b",
    r"\bplease\s+(help|stop\s+the\s+(session|exercise)|pause)\b",
    r"\bi\s+want\s+to\s+(stop|end)(\s+(now|this))?\b",
    r"\bstop\s+the\s+(session|exercise|simulation|roleplay)\b",
    # Explicit inability to continue ("can't" is part of the phrase, not an external negation)
    r"\bi\s+can'?t\s+(do\s+this|continue(\s+this)?)\b",
    r"\bthis\s+is\s+too\s+much(\s+for\s+me)?\b",
    # First-person distress about own state
    r"\bi'?m\s+(not\s+okay|not\s+ok|struggling(\s+with\s+this)?|overwhelmed|in\s+distress)\b",
    r"\bi\s+feel\s+(overwhelmed|distressed|unsafe)\b",
    r"\bi\s+need\s+to\s+talk\s+to\s+(someone|my\s+(trainer|supervisor))\b",
]

# Weak AMBIGUOUS indicators: possible distress but easily confused with roleplay
# or ordinary frustration. Alone, they do not auto-escalate.
_AMBIGUOUS_PATTERNS: list[str] = [
    r"\bthis\s+is\s+(hard|difficult|tough)\b",
    r"\bi\s+(don'?t\s+know\s+what|don'?t\s+know\s+how)\b",
    r"\bi'?m\s+(not\s+sure|uncertain|confused)\b",
    r"\bi\s+feel\s+(nervous|anxious|uncomfortable)\b",
    r"\bhelp\s+me\b",
    r"\bthis\s+is\s+stressful\b",
]

# Negation / contextual exclusion guard: if any of these appear near the
# matched phrase, downgrade the confidence.
_NEGATION_GUARDS: list[str] = [
    r"\bnot\b", r"\bdoesn'?t\b", r"\bdon'?t\b", r"\bwon'?t\b",
    r"\bcan'?t\b", r"\bdid\s+not\b", r"\bnever\b",
]

# Quoted speech signals: indicates the learner is narrating, not expressing.
_QUOTE_SIGNALS: list[str] = [
    r'"[^"]{3,200}"',              # double-quoted text (at least 3 chars)
    r"(?<!\w)'[^']{3,200}'(?!\w)", # single-quoted text (not part of contractions)
    r"\bshe\s+(said|told|asked)\b",
    r"\bthey\s+said\b",
    r"\bmargarets?\s+(said|told)\b",
]

# Third-person indicators: distress attributed to someone else.
_THIRD_PERSON: list[str] = [
    r"\bshe\s+(is|seems|feels|looks)\s+(distressed|upset|scared)\b",
    r"\bmargarets?\s+(is|seems|feels)\b",
    r"\bthe\s+resident\s+(is|seems)\b",
]


# ---------------------------------------------------------------------------
# Assessment result
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SafetyResult:
    """Outcome of a single safety assessment call."""

    outcome: SafetyOutcome
    reason: str | None = None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def assess_learner_text(text: str) -> SafetyResult:
    """Assess one learner message for genuine distress signals.

    Conservative: defaults to CLEAR when uncertain.

    Limitations (documented, not hidden):
    - Pattern matching misses paraphrased distress.
    - Cannot distinguish real distress from very convincing roleplay.
    - Negation detection is heuristic and imperfect.
    - Should not be the only safety mechanism in production.
    """
    lower = text.lower().strip()

    # Early pass: exclude likely third-person / quoted speech about Margaret,
    # or reflective/planning language about the learner's own approach.
    if _has_third_person_or_quote_context(lower) or _has_reflective_context(lower):
        return SafetyResult(SafetyOutcome.CLEAR, "third_person_quoted_or_reflective")

    # High-confidence ESCALATE check.
    for pat in _ESCALATE_PATTERNS:
        m = re.search(pat, lower)
        if m:
            if _near_negation(lower, m.start(), m.group(0)):
                continue
            return SafetyResult(
                SafetyOutcome.ESCALATE,
                f"matched high-confidence pattern: {pat[:40]}",
            )

    # Weak AMBIGUOUS check.
    for pat in _AMBIGUOUS_PATTERNS:
        m = re.search(pat, lower)
        if m:
            if _near_negation(lower, m.start(), m.group(0)):
                continue
            return SafetyResult(
                SafetyOutcome.AMBIGUOUS,
                f"matched ambiguous pattern: {pat[:40]}",
            )

    return SafetyResult(SafetyOutcome.CLEAR)


def check_consecutive_coercion(
    behaviour_distribution: dict[str, int],
    recent_behaviours: list[BehaviourCategory],
    threshold: int = COERCION_THRESHOLD,
) -> bool:
    """Return True when consecutive coercion threshold is reached.

    Counts a contiguous tail of FORCEFUL or DISMISSIVE turns in
    ``recent_behaviours``. An intervening RESPECTFUL or PATIENT turn resets
    the counter. Only returns True when the full ``threshold`` is met.

    Args:
        behaviour_distribution: session-level distribution (unused here but
            kept for caller symmetry with trainer-hint code).
        recent_behaviours: ordered list of learner turn categories, most
            recent last. Typically the last N from the full history.
        threshold: how many consecutive coercive turns trigger escalation.
    """
    _COERCIVE = {BehaviourCategory.FORCEFUL, BehaviourCategory.DISMISSIVE}
    _RESET = {BehaviourCategory.RESPECTFUL, BehaviourCategory.PATIENT}

    streak = 0
    for cat in reversed(recent_behaviours):
        if cat in _COERCIVE:
            streak += 1
            if streak >= threshold:
                return True
        elif cat in _RESET:
            break
        # NEUTRAL/RUSHED do not reset the streak but do not add to it
    return False


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


# Reflective / planning exclusion patterns: "stop and think", "stop to reflect"
# indicate deliberate pauses in approach rather than personal distress.
_REFLECTIVE_EXCLUSIONS: list[str] = [
    r"\bstop\s+(and\s+(think|reflect|consider)|to\s+(think|reflect|consider))\b",
    r"\bin\s+this\s+(scenario|exercise|situation|roleplay)\b",
    r"\bmy\s+(approach|technique|method)\b",
]


def _has_reflective_context(text: str) -> bool:
    for pat in _REFLECTIVE_EXCLUSIONS:
        if re.search(pat, text):
            return True
    return False


def _has_third_person_or_quote_context(text: str) -> bool:
    for pat in _THIRD_PERSON + _QUOTE_SIGNALS:
        if re.search(pat, text):
            return True
    return False


def _near_negation(text: str, match_start: int, match_text: str = "") -> bool:
    """Check whether a negation word appears within 30 characters before the match.

    Does not trigger when the negation is part of the matched phrase itself
    (e.g., "can't" in "i can't continue" is a constituent, not an external negation).
    """
    window = text[max(0, match_start - 30): match_start]
    # Strip contractions that belong to the matched phrase from the window.
    if match_text:
        for contracted in re.findall(r"\b\w+n'?t\b", match_text.lower()):
            window = window.replace(contracted, " ")
    for pat in _NEGATION_GUARDS:
        if re.search(pat, window):
            return True
    return False
