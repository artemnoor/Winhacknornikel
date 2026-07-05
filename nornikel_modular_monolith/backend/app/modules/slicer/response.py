"""Re-export the shared ModuleResponse envelope.

This file is kept for backwards compatibility with existing imports
(`from .response import ModuleResponse`). The actual implementation
now lives in `app.modules._shared.response` — single source of truth.
"""
from __future__ import annotations

from app.modules._shared.response import ModuleResponse, build_response

__all__ = ["ModuleResponse", "build_response"]
