"""Dependency injection for the expert_review module.

Reads the service from `app.state.services["expert_review"]` (the unified services dict).
Falls back to `app.state.expert_review_service` for backwards compatibility.
"""
from __future__ import annotations

from fastapi import Request

from .service import ExpertReviewService


def get_expert_review_service(request: Request) -> ExpertReviewService:
    services = getattr(request.app.state, "services", None) or {}
    svc = services.get("expert_review")
    if svc is not None:
        return svc  # type: ignore[return-value]
    return getattr(request.app.state, "expert_review_service")  # type: ignore[return-value]
