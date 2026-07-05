"""Dependency injection for the documents module.

Reads the service from `app.state.services["documents"]` (the unified services dict).
Falls back to `app.state.documents_service` for backwards compatibility with
callers that haven't migrated to the dict form yet.
"""
from __future__ import annotations

from fastapi import Request

from .service import DocumentService


def get_documents_service(request: Request) -> DocumentService:
    services = getattr(request.app.state, "services", None) or {}
    svc = services.get("documents")
    if svc is not None:
        return svc  # type: ignore[return-value]
    # Backwards-compat fallback.
    return getattr(request.app.state, "documents_service")  # type: ignore[return-value]
