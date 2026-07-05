from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


def _read_bool(name: str, default: str = "1") -> bool:
    raw = os.getenv(name, default).strip().lower()
    return raw not in {"0", "false", "no", "off"}


@dataclass(frozen=True)
class FactVersioningSettings:
    module_name: str = "fact_versioning"
    version: str = "1.0.0"
    use_real_fact_versioning: bool = field(default_factory=lambda: _read_bool("USE_REAL_FACT_VERSIONING", "1"))
    cache_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "FACT_VERSIONING_CACHE_DIR",
                str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "fact_versioning"),
            )
        )
    )
    max_versions_per_fact: int = field(default_factory=lambda: int(os.getenv("FACT_VERSIONING_MAX_VERSIONS_PER_FACT", "200")))
