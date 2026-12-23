"""Centralised application settings.

Values are read from environment variables (and from a ``.env`` file in the
backend directory via python-dotenv, which pydantic-settings loads
automatically).

``GEMINI_API_KEY`` is optional here so that Phases 01-02 can run offline.
Phase 03 will make it required at startup.
"""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All runtime-configurable values for the backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        # Extra fields from the environment are ignored rather than raising.
        extra="ignore",
    )

    # ── Gemini ───────────────────────────────────────────────────────────────
    gemini_api_key: str = Field(
        default="",
        description=(
            "Google Gemini API key.  Leave empty for offline/foundation tests. "
            "Phase 03+ requires a valid key."
        ),
    )
    gemini_model: str = Field(
        default="gemini-3.8-flash",
        description="Gemini model identifier used for character and evaluation calls.",
    )
    gemini_timeout_seconds: float = Field(
        default=20.0,
        description="Per-call provider timeout. Calls that exceed it fail typed, never hang.",
    )
    gemini_max_retries: int = Field(
        default=1,
        description=(
            "Retries for unambiguously transient provider errors only "
            "(timeouts, 5xx/rate style signals). Auth/config failures never retry."
        ),
    )
    gemini_max_output_tokens: int = Field(
        default=200,
        description="Output token bound for Margaret replies (voice-length responses).",
    )
    margaret_max_chars: int = Field(
        default=600,
        description="Hard character bound applied to Margaret reply text after sanitisation.",
    )

    # ── Memory engine bounds ──────────────────────────────────────────────────
    memory_history_messages: int = Field(
        default=20,
        description="Verbatim transcript messages carried into every character prompt.",
    )
    memory_summary_max_chars: int = Field(
        default=1200,
        description="Character cap for the compact conversation summary.",
    )
    memory_prompt_char_budget: int = Field(
        default=9000,
        description=(
            "Total character budget for the assembled character prompt; the "
            "recent-history window shrinks (oldest first) to stay inside it, "
            "always reserving room for persona policy and the latest message."
        ),
    )

    # ── Offline development switch ───────────────────────────────────────────
    allow_stub: bool = Field(
        default=False,
        description=(
            "MARGARET_ALLOW_STUB=1 opts into the clearly labelled offline stub "
            "adapter. Live mode (default) fails fast when GEMINI_API_KEY is absent."
        ),
    )

    # ── CORS ─────────────────────────────────────────────────────────────────
    cors_origin: str = Field(
        default="http://localhost:5173",
        description=(
            "Explicit allow-listed origin for the Vite dev server. "
            "In production, replace with the actual deployed frontend URL."
        ),
    )

    # ── App metadata ─────────────────────────────────────────────────────────
    app_version: str = "0.1.0"

    @property
    def gemini_configured(self) -> bool:
        """True when a non-empty API key is present."""
        return bool(self.gemini_api_key)


# Module-level singleton — imported by all modules that need settings.
# Instantiated once; re-used for the process lifetime.
settings = Settings()
