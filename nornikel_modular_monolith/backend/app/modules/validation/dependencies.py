"""Dependency injection for the validation module.

Reads the service from `app.state.services["validation"]` (the unified services dict).
Falls back to `app.state.validation_service` for backwards compatibility.
"""
from __future__ import annotations

from fastapi import Request

from .service import ValidationService


def get_validation_service(request: Request) -> ValidationService:
    services = getattr(request.app.state, "services", None) or {}
    svc = services.get("validation")
    if svc is not None:
        return svc  # type: ignore[return-value]
    return getattr(request.app.state, "validation_service")  # type: ignore[return-value]
