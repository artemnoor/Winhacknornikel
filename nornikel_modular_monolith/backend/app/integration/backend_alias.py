"""Integration bootstrap for Group 4 modules.

The `graph_query` module from agent 2 uses absolute imports like:
    from backend.app.modules.graph.repository import GraphRepository

This expects `backend/` to be a top-level package on sys.path. Our project
structure has `backend/app/` as the package root (added to sys.path via
conftest.py / PYTHONPATH=backend). To make graph_query's imports work
WITHOUT changing the module's source code, we register `backend` as an
alias for `app` in sys.modules.

This is the integration-layer adapter approach the user requested:
"If there is a schema conflict between modules, make an adapter inside
the integration layer, don't break the module contracts."

Usage: call `register_backend_alias()` once at app startup (before any
Group 4 module is imported). Idempotent — safe to call multiple times.
"""
from __future__ import annotations

import sys
import importlib
import importlib.abc
import importlib.machinery


_alias_registered = False


class _BackendAliasLoader(importlib.abc.Loader):
    """Loader that returns the real module when asked to load `backend.app.X`."""

    def __init__(self, real_name: str):
        self.real_name = real_name

    def create_module(self, spec):
        return None  # Use default module creation, then we'll swap.

    def exec_module(self, module):
        real_mod = importlib.import_module(self.real_name)
        # Copy all attributes from the real module to our alias module.
        module.__dict__.update(real_mod.__dict__)
        module.__name__ = real_mod.__name__  # Keep real name for clarity


class _BackendAliasFinder(importlib.abc.MetaPathFinder):
    """Meta path finder that resolves `backend.app.X` → `app.X`.

    When Python sees `from backend.app.modules.graph.repository import ...`,
    it walks sys.meta_path asking each finder if it can handle
    `backend.app.modules.graph.repository`. Our finder says "yes" and
    redirects to `app.modules.graph.repository`.
    """

    def find_spec(self, fullname, path, target=None):
        if not fullname.startswith("backend.app"):
            return None
        # Translate `backend.app.foo.bar` → `app.foo.bar`
        real_name = fullname[len("backend."):]
        try:
            real_spec = importlib.util.find_spec(real_name)
        except (ModuleNotFoundError, ValueError):
            return None
        if real_spec is None:
            return None
        # Create a new spec pointing to the real module, but with our alias name.
        return importlib.machinery.ModuleSpec(
            fullname,
            _BackendAliasLoader(real_name),
            origin=real_spec.origin,
            is_package=real_spec.submodule_search_locations is not None,
        )


def register_backend_alias() -> None:
    """Register `backend` as an alias for `app` in sys.modules.

    After this call, `from backend.app.modules.graph...` resolves to the
    same modules as `from app.modules.graph...`.
    """
    global _alias_registered
    if _alias_registered:
        return

    # Register the meta path finder FIRST, so any `backend.app.X` import
    # triggers our finder which redirects to `app.X`.
    finder = _BackendAliasFinder()
    if not any(isinstance(f, _BackendAliasFinder) for f in sys.meta_path):
        sys.meta_path.insert(0, finder)

    # Pre-register `backend` and `backend.app` as packages so Python knows
    # they exist. The finder will handle submodules.
    import types
    if "backend" not in sys.modules:
        backend_pkg = types.ModuleType("backend")
        backend_pkg.__path__ = []  # mark as package
        sys.modules["backend"] = backend_pkg

    # Import `app` and alias it as `backend.app`.
    import app  # noqa: F401
    sys.modules["backend.app"] = app

    _alias_registered = True
