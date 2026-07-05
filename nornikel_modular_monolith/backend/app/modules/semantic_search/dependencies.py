"""Dependency injection for the semantic_search module.

Reads the service from `app.state.services["semantic_search"]` (the unified services dict).
Falls back to `app.state.semantic_search_service` for backwards compatibility.
"""
from __future__ import annotations

from fastapi import Request

from .service import SemanticSearchService


def get_semantic_search_service(request: Request) -> SemanticSearchService:
    services = getattr(request.app.state, "services", None) or {}
    svc = services.get("semantic_search")
    if svc is not None:
        return svc  # type: ignore[return-value]
    return getattr(request.app.state, "semantic_search_service")  # type: ignore[return-value]
