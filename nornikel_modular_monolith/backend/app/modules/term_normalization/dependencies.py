"""Dependency injection for the term_normalization module.

Reads the service from `app.state.services["term_normalization"]` (the unified services dict).
Falls back to `app.state.term_normalization_service` for backwards compatibility.
"""
from __future__ import annotations

from fastapi import Request

from .service import TermNormalizationService


def get_term_normalization_service(request: Request) -> TermNormalizationService:
    services = getattr(request.app.state, "services", None) or {}
    svc = services.get("term_normalization")
    if svc is not None:
        return svc  # type: ignore[return-value]
    return getattr(request.app.state, "term_normalization_service")  # type: ignore[return-value]
