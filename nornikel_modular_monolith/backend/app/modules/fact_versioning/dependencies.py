"""Dependency injection for the fact_versioning module.

Reads the service from `app.state.services["fact_versioning"]` (the unified services dict).
Falls back to `app.state.fact_versioning_service` for backwards compatibility.
"""
from __future__ import annotations

from fastapi import Request

from .service import FactVersioningService


def get_fact_versioning_service(request: Request) -> FactVersioningService:
    services = getattr(request.app.state, "services", None) or {}
    svc = services.get("fact_versioning")
    if svc is not None:
        return svc  # type: ignore[return-value]
    return getattr(request.app.state, "fact_versioning_service")  # type: ignore[return-value]
