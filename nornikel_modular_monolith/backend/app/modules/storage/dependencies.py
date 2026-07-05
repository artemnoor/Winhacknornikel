"""Dependency injection for the storage module.

Reads the service from `app.state.services["storage"]` (the unified services dict).
Falls back to `app.state.storage_service` for backwards compatibility with
callers that haven't migrated to the dict form yet.
"""
from __future__ import annotations

from fastapi import Request

from .service import StorageService


def get_storage_service(request: Request) -> StorageService:
    services = getattr(request.app.state, "services", None) or {}
    svc = services.get("storage")
    if svc is not None:
        return svc  # type: ignore[return-value]
    # Backwards-compat fallback.
    return getattr(request.app.state, "storage_service")  # type: ignore[return-value]
