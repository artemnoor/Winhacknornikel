"""Dependency injection for the ocr module.

Reads the service from `app.state.services["ocr"]` (the unified services dict).
Falls back to `app.state.ocr_service` for backwards compatibility with
callers that haven't migrated to the dict form yet.
"""
from __future__ import annotations

from fastapi import Request

from .service import OcrService


def get_ocr_service(request: Request) -> OcrService:
    services = getattr(request.app.state, "services", None) or {}
    svc = services.get("ocr")
    if svc is not None:
        return svc  # type: ignore[return-value]
    # Backwards-compat fallback.
    return getattr(request.app.state, "ocr_service")  # type: ignore[return-value]
