from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


def _read_bool(name: str, default: str = "1") -> bool:
    raw = os.getenv(name, default).strip().lower()
    return raw not in {"0", "false", "no", "off"}


@dataclass(frozen=True)
class GraphQuerySettings:
    module_name: str = "graph_query"
    version: str = "1.0.0"
    use_real_graph_query: bool = field(default_factory=lambda: _read_bool("USE_REAL_GRAPH_QUERY", "1"))
    cache_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "GRAPH_QUERY_CACHE_DIR",
                str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "graph_query"),
            )
        )
    )
    graph_cache_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "GRAPH_QUERY_GRAPH_CACHE_DIR",
                os.getenv(
                    "GRAPH_CACHE_DIR",
                    str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "graph"),
                ),
            )
        )
    )
