from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


def _read_bool(name: str, default: str = "1") -> bool:
    raw = os.getenv(name, default).strip().lower()
    return raw not in {"0", "false", "no", "off"}


@dataclass(frozen=True)
class QueryRouterSettings:
    module_name: str = "query_router"
    version: str = "1.0.0"
    use_real_query_router: bool = field(default_factory=lambda: _read_bool("USE_REAL_QUERY_ROUTER", "1"))
    cache_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "QUERY_ROUTER_CACHE_DIR",
                str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "query_router"),
            )
        )
    )
