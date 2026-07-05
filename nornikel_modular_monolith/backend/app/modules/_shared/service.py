"""Base class for module services — eliminates the boilerplate
`health()` / `status()` / `mock()` duplication across modules.

Each module's service used to repeat the same three methods with only minor
variations (module name, mode flag, dependencies list). `BaseModuleService`
extracts that pattern. Subclasses provide:

  - `module_name` (class attr)
  - `version` (class attr or instance attr from settings)
  - `_mode()` — returns "real" / "mock" / "partial" / "skipped"
  - `_dependencies()` — returns list of pip dep names
  - `_status_extra()` — module-specific data for /status (counts, paths, etc.)
  - `_mock_example()` — dict for the /mock example payload

Subclasses still own their own schemas and business logic — only the
envelope boilerplate is shared.
"""
from __future__ import annotations

from typing import Any

from .response import ModuleResponse, build_response


class BaseModuleService:
    """Mixin/base class providing health/status/mock boilerplate.

    Subclasses MUST set:
      - module_name: str
      - version: str

    Subclasses SHOULD override:
      - _mode() -> str  (default: "real")
      - _dependencies() -> list[str]
      - _status_extra() -> dict[str, Any]
      - _mock_example() -> dict[str, Any]
    """

    module_name: str = "unknown"
    version: str = "1.0.0"

    # ---------- public API ----------

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            module=self.module_name,
            version=self.version,
            data={
                "module": self.module_name,
                "healthy": True,
                "mode": self._mode(),
            },
        )

    def status(self) -> ModuleResponse:
        """Return module status. Subclasses can override for custom logic,
        but the default implementation pulls everything from helpers."""
        data: dict[str, Any] = {
            "mode": self._mode(),
        }
        data.update(self._status_extra())
        deps = self._dependencies()
        if deps:
            data["dependencies"] = deps
        return build_response(
            status="ok",
            module=self.module_name,
            version=self.version,
            data=data,
            debug={"repository": self.__class__.__name__},
        )

    def mock(self) -> ModuleResponse:
        return build_response(
            status="mock",
            module=self.module_name,
            version=self.version,
            data={
                "mode": "fallback",
                "message": f"{self.module_name} module mock response",
                "example": self._mock_example(),
            },
            debug={"mode": "demo"},
        )

    # ---------- helpers for subclasses ----------

    def _mode(self) -> str:
        """Override to return current mode. Default: 'real'."""
        return "real"

    def _dependencies(self) -> list[str]:
        """Override to return list of pip dependencies. Default: empty."""
        return []

    def _status_extra(self) -> dict[str, Any]:
        """Override to add module-specific fields to /status. Default: empty."""
        return {}

    def _mock_example(self) -> dict[str, Any]:
        """Override to provide an example payload for /mock. Default: empty."""
        return {}
