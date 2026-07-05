"""Shared building blocks for all modules of the modular monolith.

This package contains the unified `ModuleResponse` envelope and the
`BaseModuleService` mixin that provides the boilerplate `health()`,
`status()`, and `mock()` implementations every module needs.

Goal: eliminate the ~150 lines of duplication per module that previously
existed because each module had its own `response.py` with an identical
`ModuleResponse` class and its own copy of `health()`/`status()`/`mock()`
in `service.py`.

This does NOT introduce shared DTOs — modules still own their own schemas.
Only the response envelope and the boilerplate methods are shared.
"""
from __future__ import annotations

from .response import ModuleResponse, build_response
from .service import BaseModuleService
from .cache import ttl_cached, status_cache_key

__all__ = [
    "ModuleResponse",
    "build_response",
    "BaseModuleService",
    "ttl_cached",
    "status_cache_key",
]
