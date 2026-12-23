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
