"""Mounts all v1 sub-routers under /api/v1."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import health, sessions

router = APIRouter(prefix="/api/v1")

router.include_router(health.router)
router.include_router(sessions.router)
