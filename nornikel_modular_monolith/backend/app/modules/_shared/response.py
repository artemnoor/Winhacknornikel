"""Unified response envelope for all modules.

Previously each module had its own copy of `ModuleResponse` + `build_response`
in `response.py`. This file is the single source of truth — modules import
from `app.modules._shared.response` instead.

The shape is intentionally identical to the previous per-module copies so
that no API contract changes — only the import path changes.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ModuleResponse(BaseModel):
    """Standard envelope returned by every module endpoint.

    Fields:
      - status: lifecycle status of the response ("ok", "real", "mock",
        "skipped", "failed", etc.)
      - module: name of the module that produced the response
      - version: module version string
      - data: module-specific payload
      - warnings: non-fatal issues the caller should be aware of
      - errors: fatal issues (when status == "failed")
      - debug: optional diagnostic info (resolved sources, timings, etc.)
      - confidence: 0..1 confidence score if applicable, else None
    """
    status: str
    module: str = "unknown"
    version: str = "1.0.0"
    data: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    debug: dict[str, Any] = Field(default_factory=dict)
    confidence: float | None = None


def build_response(
    *,
    status: str,
    module: str = "unknown",
    data: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
    errors: list[str] | None = None,
    debug: dict[str, Any] | None = None,
    confidence: float | None = None,
    version: str = "1.0.0",
) -> ModuleResponse:
    """Construct a `ModuleResponse` with sensible defaults for empty fields."""
    return ModuleResponse(
        status=status,
        module=module,
        version=version,
        data=data or {},
        warnings=warnings or [],
        errors=errors or [],
        debug=debug or {},
        confidence=confidence,
    )
