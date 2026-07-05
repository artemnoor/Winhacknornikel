"""Dependency injection for the relations module.

Reads the service from `app.state.services["relations"]` (the unified services dict).
Falls back to `app.state.relations_service` for backwards compatibility.
"""
from __future__ import annotations

from fastapi import Request

from .service import RelationsService


def get_relations_service(request: Request) -> RelationsService:
    services = getattr(request.app.state, "services", None) or {}
    svc = services.get("relations")
    if svc is not None:
        return svc  # type: ignore[return-value]
    return getattr(request.app.state, "relations_service")  # type: ignore[return-value]
