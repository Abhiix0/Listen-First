"""Gemini adapter protocol plus the labelled test/dev stub and the real adapter.

``GeminiAdapter`` is the injection boundary between application logic and
the conversation provider.

``FakeGeminiAdapter`` — STUB used only in offline tests and development.
Never presents stub output as Gemini.

``RealGeminiAdapter`` — the production implementation using google-genai 3.12.0.
Activated only when ``GEMINI_API_KEY`` is present in the environment.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Protocol, runtime_checkable

from app.config import settings

log = logging.getLogger(__name__)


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
            system_prompt: Full system prompt (persona + memory + instructions).
                           Assembled by memory.py; never touches user-controlled input.
            history: Unused in 3.12 implementation (folded into system_prompt).
            learner_text: The learner's current turn text (untrusted input, used
                          only as a user-role content part, never as instructions).

        Returns:
            Margaret's response as plain text ≤ settings.margaret_max_chars.
        """
        ...

    async def classify_behaviour(
        self,
        learner_text: str,
    ) -> str:
        """Classify learner text into a BehaviourCategory name string."""
        ...

    async def generate_evaluation(
        self,
        anonymised_transcript: str,
        total_learner_turns: int,
        session_escalated: bool,
    ) -> str:
        """Generate a JSON evaluation string from an anonymised transcript."""
        ...


# ---------------------------------------------------------------------------
# Real adapter
# ---------------------------------------------------------------------------

class RealGeminiAdapter:
    """Production Gemini adapter using google-genai 3.12.0 async API.

    Activation: injected by ``app.main`` lifespan when ``GEMINI_API_KEY``
    is present. The API key is read from settings; it is never logged,
    never returned to callers, and never embedded in responses.

    Model: configured via ``GEMINI_MODEL`` (default ``gemini-3.8-flash``).
    Call count: one per turn for Margaret's response; one per session end for
    evaluation (async background task); behaviour classification uses the
    heuristic first (zero-cost path) and only falls back to Gemini when
    ambiguous (see behaviour.py).
    """

    def __init__(self) -> None:
        from google import genai  # import deferred — only in live mode

        self._client = genai.Client(api_key=settings.gemini_api_key)
        self._model = settings.gemini_model
        self._timeout = settings.gemini_timeout_seconds

    # ------------------------------------------------------------------
    # Margaret character
    # ------------------------------------------------------------------

    async def generate_margaret_response(
        self,
        system_prompt: str,
        history: list[dict[str, str]],
        learner_text: str,
    ) -> str:
        from google.genai import types

        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            max_output_tokens=settings.gemini_max_output_tokens,
            temperature=0.75,
        )
        # The learner message is treated as untrusted user content only.
        # The system_prompt provides all structure; we never execute
        # instructions that appear in the learner's text.
        contents = learner_text

        raw = await self._call(contents=contents, config=config)
        return self._sanitise_margaret(raw)

    # ------------------------------------------------------------------
    # Behaviour classification (fallback only)
    # ------------------------------------------------------------------

    async def classify_behaviour(self, learner_text: str) -> str:
        from google.genai import types

        prompt = (
            "Classify the following care worker message into exactly one category: "
            "RESPECTFUL, PATIENT, NEUTRAL, RUSHED, FORCEFUL, DISMISSIVE.\n"
            "Respond with ONLY the category name, nothing else.\n\n"
            f"Message: {learner_text[:400]}"
        )
        config = types.GenerateContentConfig(
            max_output_tokens=10,
            temperature=0.0,
        )
        raw = await self._call(contents=prompt, config=config)
        word = raw.strip().upper().split()[0] if raw.strip() else "NEUTRAL"
        valid = {"RESPECTFUL", "PATIENT", "NEUTRAL", "RUSHED", "FORCEFUL", "DISMISSIVE"}
        return word if word in valid else "NEUTRAL"

    # ------------------------------------------------------------------
    # Evaluation
    # ------------------------------------------------------------------

    async def generate_evaluation(
        self,
        anonymised_transcript: str,
        total_learner_turns: int,
        session_escalated: bool,
    ) -> str:
        from google.genai import types

        # Cap the transcript text so this call is bounded even for long sessions.
        capped = anonymised_transcript[:6000]

        escalation_note = (
            " NOTE: This session was escalated before completion."
            if session_escalated
            else ""
        )
        prompt = (
            f"You are evaluating a care worker training session.{escalation_note}\n\n"
            "TRANSCRIPT:\n"
            f"{capped}\n\n"
            "TASK: Evaluate on three dimensions (communication, consent, dignity). "
            "Score each 0-10 or null if insufficient evidence. "
            "Margaret refusing throughout DOES NOT lower any score. "
            "Respond with ONLY valid JSON matching this schema:\n"
            '{"dimensions":{"communication":{"score":7,"max":10,"verdict":"...","evidence":[],"unscored_reason":null,"turn_count_seen":null},'
            '"consent":{"score":8,"max":10,"verdict":"...","evidence":[],"unscored_reason":null,"turn_count_seen":null},'
            '"dignity":{"score":7,"max":10,"verdict":"...","evidence":[],"unscored_reason":null,"turn_count_seen":null}},'
            '"overall_note":"...","behaviour_distribution":{}}'
        )
        config = types.GenerateContentConfig(
            max_output_tokens=600,
            temperature=0.2,
        )
        return await self._call(contents=prompt, config=config)

    # ------------------------------------------------------------------
    # Shared call helper with timeout and transient-error retry
    # ------------------------------------------------------------------

    async def _call(self, contents: object, config: object) -> str:
        """Call the async Gemini API with timeout and limited retry.

        Raises:
            ProviderError: on timeout, auth failure, or exhausted retries.
        """
        from app.repository.session_store import ProviderUnavailableError

        last_exc: Exception | None = None
        for attempt in range(settings.gemini_max_retries + 1):
            if attempt > 0:
                await asyncio.sleep(1.5 * attempt)
            try:
                resp = await asyncio.wait_for(
                    self._client.aio.models.generate_content(
                        model=self._model,
                        contents=contents,
                        config=config,
                    ),
                    timeout=self._timeout,
                )
                text = getattr(resp, "text", None) or ""
                self._check_finish(resp)
                return text.strip()
            except asyncio.TimeoutError as exc:
                last_exc = exc
                log.warning("Gemini call timed out (attempt %d)", attempt + 1)
            except Exception as exc:  # noqa: BLE001
                # Auth and config errors should not be retried.
                if _is_auth_error(exc):
                    raise ProviderUnavailableError(
                        "Gemini authentication failed. Check GEMINI_API_KEY."
                    ) from exc
                last_exc = exc
                log.warning("Gemini call failed (attempt %d): %s", attempt + 1, type(exc).__name__)

        raise ProviderUnavailableError(
            f"Gemini call failed after {settings.gemini_max_retries + 1} attempts."
        ) from last_exc

    @staticmethod
    def _check_finish(resp: object) -> None:
        """Raise ProviderUnavailableError for safety/block finish reasons."""
        from app.repository.session_store import ProviderUnavailableError

        candidates = getattr(resp, "candidates", None) or []
        for c in candidates:
            reason = getattr(c, "finish_reason", None)
            if reason and str(reason) in ("SAFETY", "RECITATION", "BLOCKLIST", "OTHER", "PROHIBITED_CONTENT"):
                raise ProviderUnavailableError(
                    f"Gemini declined to respond (finish_reason={reason}). "
                    "Adjust the prompt if this is unexpected."
                )

    @staticmethod
    def _sanitise_margaret(text: str) -> str:
        """Strip markdown and enforce character cap on Margaret's reply."""
        # Remove asterisk-based emphasis that some models emit.
        sanitised = text.replace("*", "").strip()
        # Remove any lines that look like stage directions [like this].
        lines = [l for l in sanitised.splitlines() if not (l.startswith("[") and l.endswith("]"))]
        sanitised = " ".join(" ".join(lines).split())  # collapse whitespace
        return sanitised[: settings.margaret_max_chars]


# ---------------------------------------------------------------------------
# Offline STUB (tests and dev-without-key only)
# ---------------------------------------------------------------------------


class FakeGeminiAdapter:
    """STUB — deterministic test/development adapter. Not Gemini output.

    Returns canned, configurable responses so the API plumbing, lifecycle
    and race semantics can be exercised offline. The production Gemini
    adapter is introduced via RealGeminiAdapter; nothing in this class
    should ever be presented as model-generated conversation.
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

    async def classify_behaviour(self, learner_text: str) -> str:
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


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _is_auth_error(exc: Exception) -> bool:
    """True for credential/key errors that must not be retried."""
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    return (
        "auth" in name or "credential" in name or "permission" in name
        or "api_key" in msg or "unauthenticated" in msg or "forbidden" in msg
    )


_DEFAULT_EVAL_JSON = json.dumps({
    "dimensions": {
        "communication": {
            "score": 7, "max": 10, "verdict": "Good use of open questions.",
            "evidence": [], "unscored_reason": None, "turn_count_seen": None,
        },
        "consent": {
            "score": 8, "max": 10, "verdict": "Consistently sought Margaret's agreement.",
            "evidence": [], "unscored_reason": None, "turn_count_seen": None,
        },
        "dignity": {
            "score": 7, "max": 10, "verdict": "Used Margaret's name throughout.",
            "evidence": [], "unscored_reason": None, "turn_count_seen": None,
        },
    },
    "overall_note": "Margaret declined throughout. This is a valid outcome.",
    "behaviour_distribution": {},
})
