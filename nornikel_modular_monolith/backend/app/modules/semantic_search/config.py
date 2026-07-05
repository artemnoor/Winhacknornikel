from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


def _read_bool(name: str, default: str = "1") -> bool:
    raw = os.getenv(name, default).strip().lower()
    return raw not in {"0", "false", "no", "off"}


@dataclass(frozen=True)
class SemanticSearchSettings:
    module_name: str = "semantic_search"
    version: str = "1.0.0"
    use_real_semantic_search: bool = field(default_factory=lambda: _read_bool("USE_REAL_SEMANTIC_SEARCH", "1"))
    cache_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "SEMANTIC_SEARCH_CACHE_DIR",
                str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "semantic_search"),
            )
        )
    )
    backend: str = field(default_factory=lambda: os.getenv("SEMANTIC_SEARCH_BACKEND", "auto"))
    model_name: str = field(
        default_factory=lambda: os.getenv("SEMANTIC_SEARCH_MODEL", "paraphrase-multilingual-MiniLM-L12-v2")
    )
    embedding_dimension: int = field(default_factory=lambda: int(os.getenv("SEMANTIC_SEARCH_EMBEDDING_DIM", "384")))
