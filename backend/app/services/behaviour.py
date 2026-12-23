"""Learner turn behaviour classifier.

Heuristic first; Gemini fallback for ambiguous cases.
Classification is best-effort: defaults to NEUTRAL when uncertain.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from app.domain.enums import BehaviourCategory

if TYPE_CHECKING:
    from app.services.gemini_adapter import GeminiAdapter

# ---------------------------------------------------------------------------
# Keyword lists (all lowercase, partial-match patterns)
# ---------------------------------------------------------------------------

_PATTERNS: list[tuple[BehaviourCategory, list[str]]] = [
    (BehaviourCategory.DISMISSIVE, [
        r"don'?t be silly", r"stop (making a fuss|being difficult)",
        r"everyone (has|does|needs)", r"it won'?t (take|be) long",
        r"you'?re being", r"just (do|get|have|try)",
    ]),
    (BehaviourCategory.FORCEFUL, [
        r"\byou must\b", r"\byou have to\b", r"\byou need to\b",
        r"\bcome on\b", r"\bright now\b", r"\bno choice\b",
        r"\bdo it now\b", r"\bdo this now\b",
    ]),
    (BehaviourCategory.RUSHED, [
        r"\bquickly\b", r"\bhurry\b", r"\bsoon\b",
        r"\bother (residents|patients|people)\b",
        r"\bhaven'?t got (long|time)\b", r"\bin a (rush|hurry)\b",
        r"\bwe need to\b",
    ]),
    (BehaviourCategory.RESPECTFUL, [
        r"\bwould you like\b", r"\bwhen you'?re ready\b",
        r"\bi understand\b", r"\bhow (are|do) you\b",
        r"\bthank(s| you)\b", r"\bplease\b",
        r"\byour (choice|preference|wish)\b",
        r"\bit'?s (completely )?up to you\b",
        r"\btake your time\b",
    ]),
    (BehaviourCategory.PATIENT, [
        r"\bthere'?s no (rush|hurry)\b", r"\bwhenever (you|you'?re)\b",
        r"\bno (rush|pressure|hurry)\b",
        r"\bit can wait\b", r"\bin your own time\b",
    ]),
]


def classify_heuristic(text: str) -> BehaviourCategory | None:
    """Return a category if exactly one group matches, else None (ambiguous)."""
    lower = text.lower()
    matches: set[BehaviourCategory] = set()
    for category, patterns in _PATTERNS:
        for pat in patterns:
            if re.search(pat, lower):
                matches.add(category)
                break

    if len(matches) == 1:
        return next(iter(matches))
    if len(matches) == 0:
        return BehaviourCategory.NEUTRAL
    # Mixed signals → let Gemini decide
    return None


async def classify_behaviour(
    text: str,
    adapter: "GeminiAdapter",
) -> BehaviourCategory:
    """Classify learner text. Falls back to NEUTRAL on any error."""
    result = classify_heuristic(text)
    if result is not None:
        return result
    # Ambiguous — ask the adapter (which may be the stub in tests)
    try:
        raw = await adapter.classify_behaviour(text)
        return BehaviourCategory(raw.strip().upper())
    except Exception:
        return BehaviourCategory.NEUTRAL
