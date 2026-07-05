"""Dependency injection for the entities module.

Reads the service from `app.state.services["entities"]` (the unified services dict).
Falls back to `app.state.entities_service` for backwards compatibility.
"""
from __future__ import annotations

from fastapi import Request

from .service import EntitiesService


def get_entities_service(request: Request) -> EntitiesService:
    services = getattr(request.app.state, "services", None) or {}
    svc = services.get("entities")
    if svc is not None:
        return svc  # type: ignore[return-value]
    return getattr(request.app.state, "entities_service")  # type: ignore[return-value]
