"""Dependency injection for the contradictions module.

Reads the service from `app.state.services["contradictions"]` (the unified services dict).
Falls back to `app.state.contradictions_service` for backwards compatibility.
"""
from __future__ import annotations

from fastapi import Request

from .service import ContradictionsService


def get_contradictions_service(request: Request) -> ContradictionsService:
    services = getattr(request.app.state, "services", None) or {}
    svc = services.get("contradictions")
    if svc is not None:
        return svc  # type: ignore[return-value]
    return getattr(request.app.state, "contradictions_service")  # type: ignore[return-value]
