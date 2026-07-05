"""Re-export the shared ModuleResponse envelope."""
from __future__ import annotations

from app.modules._shared.response import ModuleResponse, build_response

__all__ = ["ModuleResponse", "build_response"]
