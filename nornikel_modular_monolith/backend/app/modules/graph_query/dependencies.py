"""Dependency injection for the graph_query module.

Reads the service from `app.state.services["graph_query"]` (the unified services dict).
Falls back to `app.state.graph_query_service` for backwards compatibility.
"""
from __future__ import annotations

from fastapi import Request

from .service import GraphQueryService


def get_graph_query_service(request: Request) -> GraphQueryService:
    services = getattr(request.app.state, "services", None) or {}
    svc = services.get("graph_query")
    if svc is not None:
        return svc  # type: ignore[return-value]
    return getattr(request.app.state, "graph_query_service")  # type: ignore[return-value]
