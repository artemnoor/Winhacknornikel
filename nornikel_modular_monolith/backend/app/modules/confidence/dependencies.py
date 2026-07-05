"""Dependency injection for the confidence module.

Reads the service from `app.state.services["confidence"]` (the unified services dict).
Falls back to `app.state.confidence_service` for backwards compatibility.
"""
from __future__ import annotations

from fastapi import Request

from .service import ConfidenceService


def get_confidence_service(request: Request) -> ConfidenceService:
    services = getattr(request.app.state, "services", None) or {}
    svc = services.get("confidence")
    if svc is not None:
        return svc  # type: ignore[return-value]
    return getattr(request.app.state, "confidence_service")  # type: ignore[return-value]
