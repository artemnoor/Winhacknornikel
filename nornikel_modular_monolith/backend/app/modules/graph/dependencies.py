"""Dependency injection for the graph module.

Reads the service from `app.state.services["graph"]` (the unified services dict).
Falls back to `app.state.graph_service` for backwards compatibility.
"""
from __future__ import annotations

from fastapi import Request

from .service import GraphService


def get_graph_service(request: Request) -> GraphService:
    services = getattr(request.app.state, "services", None) or {}
    svc = services.get("graph")
    if svc is not None:
        return svc  # type: ignore[return-value]
    return getattr(request.app.state, "graph_service")  # type: ignore[return-value]
