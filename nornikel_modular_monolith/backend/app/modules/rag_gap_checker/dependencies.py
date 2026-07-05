"""Dependency injection for rag_gap_checker."""
from __future__ import annotations
from fastapi import Request
from .service import GapCheckerService


def get_gap_checker_service(request: Request) -> GapCheckerService:
    services = getattr(request.app.state, "services", None) or {}
    svc = services.get("rag_gap_checker")
    if svc is not None:
        return svc  # type: ignore[return-value]
    return getattr(request.app.state, "rag_gap_checker_service")  # type: ignore[return-value]
