"""Entity Verifier response helpers."""
from __future__ import annotations

from typing import Any

from app.modules._shared.response import ModuleResponse as SharedModuleResponse, build_response

# Re-export for consistency with other modules
ModuleResponse = SharedModuleResponse

__all__ = ["ModuleResponse", "build_response"]
