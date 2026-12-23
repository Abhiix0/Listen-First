"""Gemini adapter protocol and fake implementation.

``GeminiAdapter`` is the injection boundary between application logic and
the Gemini API.  All tests use ``FakeGeminiAdapter``; ``RealGeminiAdapter``
is wired in Phase 03 when a valid ``GEMINI_API_KEY`` is present.

The protocol deliberately keeps the interface narrow so the fake remains
trivially correct and the real adapter can be swapped without touching
service code.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class GeminiAdapter(Protocol):
    """Minimal interface required by session_service for AI calls."""

    async def generate_margaret_response(
        self,
        system_prompt: str,
        history: list[dict[str, str]],
        learner_text: str,
    ) -> str:
        """Generate Margaret's in-character reply.

        Args:
            system_prompt: Full system prompt including identity, memory,
                           structured facts and instructions.
            history: List of ``{"role": "learner"|"margaret", "text": str}``
                     dicts representing the recent conversation history.
            learner_text: The learner's current message.

        Returns:
            Margaret's response text (plain string, ≤ 120 words per policy).
        """
        ...

    async def classify_behaviour(
        self,
        learner_text: str,
    ) -> str:
        """Classify learner text into a BehaviourCategory name.

        Returns one of: RESPECTFUL, PATIENT, NEUTRAL, RUSHED, FORCEFUL,
        DISMISSIVE.  The heuristic classifier in behaviour.py calls this
        only when keyword matching is inconclusive.
        """
        ...

    async def generate_evaluation(
        self,
        anonymised_transcript: str,
        total_learner_turns: int,
        session_escalated: bool,
    ) -> str:
        """Generate a JSON evaluation string from an anonymised transcript.

        Returns a JSON string that evaluation.py parses and validates.
        """
        ...


class FakeGeminiAdapter:
    """Deterministic test double for GeminiAdapter.

    Returns canned, configurable responses.  No network calls, no API key.
    """

    def __init__(
        self,
        margaret_response: str = "I'm quite alright, thank you.",
        behaviour_response: str = "NEUTRAL",
        evaluation_json: str | None = None,
        raise_on_margaret: Exception | None = None,
        raise_on_evaluation: Exception | None = None,
    ) -> None:
        self.margaret_response = margaret_response
        self.behaviour_response = behaviour_response
        self.evaluation_json = evaluation_json or _DEFAULT_EVAL_JSON
        self.raise_on_margaret = raise_on_margaret
        self.raise_on_evaluation = raise_on_evaluation
        # Call counters for test assertions.
        self.margaret_call_count = 0
        self.behaviour_call_count = 0
        self.evaluation_call_count = 0

    async def generate_margaret_response(
        self,
        system_prompt: str,
        history: list[dict[str, str]],
        learner_text: str,
    ) -> str:
        self.margaret_call_count += 1
        if self.raise_on_margaret:
            raise self.raise_on_margaret
        return self.margaret_response

    async def classify_behaviour(
        self,
        learner_text: str,
    ) -> str:
        self.behaviour_call_count += 1
        return self.behaviour_response

    async def generate_evaluation(
        self,
        anonymised_transcript: str,
        total_learner_turns: int,
        session_escalated: bool,
    ) -> str:
        self.evaluation_call_count += 1
        if self.raise_on_evaluation:
            raise self.raise_on_evaluation
        return self.evaluation_json


_DEFAULT_EVAL_JSON = """{
  "dimensions": {
    "communication": {
      "score": 7,
      "max": 10,
      "verdict": "Good use of open questions.",
      "evidence": [],
      "unscored_reason": null,
      "turn_count_seen": null
    },
    "consent": {
      "score": 8,
      "max": 10,
      "verdict": "Consistently sought Margaret's agreement.",
      "evidence": [],
      "unscored_reason": null,
      "turn_count_seen": null
    },
    "dignity": {
      "score": 7,
      "max": 10,
      "verdict": "Used Margaret's name throughout.",
      "evidence": [],
      "unscored_reason": null,
      "turn_count_seen": null
    }
  },
  "overall_note": "Margaret declined throughout. This is a valid outcome.",
  "behaviour_distribution": {}
}"""
