"""Dependency injection for the search module.

Reads the service from `app.state.services["search"]` (the unified services dict).
Falls back to `app.state.search_service` for backwards compatibility.
"""
from __future__ import annotations

from fastapi import Request

from .service import SearchService


def get_search_service(request: Request) -> SearchService:
    services = getattr(request.app.state, "services", None) or {}
    svc = services.get("search")
    if svc is not None:
        return svc  # type: ignore[return-value]
    return getattr(request.app.state, "search_service")  # type: ignore[return-value]
