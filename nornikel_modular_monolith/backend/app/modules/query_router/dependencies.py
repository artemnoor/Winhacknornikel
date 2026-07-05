"""Dependency injection for the query_router module.

Reads the service from `app.state.services["query_router"]` (the unified services dict).
Falls back to `app.state.query_router_service` for backwards compatibility.
"""
from __future__ import annotations

from fastapi import Request

from .service import QueryRouterService


def get_query_router_service(request: Request) -> QueryRouterService:
    services = getattr(request.app.state, "services", None) or {}
    svc = services.get("query_router")
    if svc is not None:
        return svc  # type: ignore[return-value]
    return getattr(request.app.state, "query_router_service")  # type: ignore[return-value]
