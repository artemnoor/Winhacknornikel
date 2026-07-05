"""Dependency injection for the slicer module.

Reads the service from `app.state.services["slicer"]` (the unified services dict).
Falls back to `app.state.slicer_service` for backwards compatibility with
callers that haven't migrated to the dict form yet.
"""
from __future__ import annotations

from fastapi import Request

from .service import SlicerService


def get_slicer_service(request: Request) -> SlicerService:
    services = getattr(request.app.state, "services", None) or {}
    svc = services.get("slicer")
    if svc is not None:
        return svc  # type: ignore[return-value]
    # Backwards-compat fallback.
    return getattr(request.app.state, "slicer_service")  # type: ignore[return-value]
