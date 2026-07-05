"""Dependency injection for the parser module.

Reads the service from `app.state.services["parser"]` (the unified services dict).
Falls back to `app.state.parser_service` for backwards compatibility with
callers that haven't migrated to the dict form yet.
"""
from __future__ import annotations

from fastapi import Request

from .service import ParserService


def get_parser_service(request: Request) -> ParserService:
    services = getattr(request.app.state, "services", None) or {}
    svc = services.get("parser")
    if svc is not None:
        return svc  # type: ignore[return-value]
    # Backwards-compat fallback.
    return getattr(request.app.state, "parser_service")  # type: ignore[return-value]
