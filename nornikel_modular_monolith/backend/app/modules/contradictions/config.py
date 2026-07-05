from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


def _read_bool(name: str, default: str = "1") -> bool:
    raw = os.getenv(name, default).strip().lower()
    return raw not in {"0", "false", "no", "off"}


@dataclass(frozen=True)
class ContradictionsSettings:
    module_name: str = "contradictions"
    version: str = "1.0.0"
    use_real_contradictions: bool = field(default_factory=lambda: _read_bool("USE_REAL_CONTRADICTIONS", "1"))
    cache_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "CONTRADICTIONS_CACHE_DIR",
                str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "contradictions"),
            )
        )
    )
    max_items_per_document: int = field(default_factory=lambda: int(os.getenv("CONTRADICTIONS_MAX_ITEMS_PER_DOCUMENT", "500")))
