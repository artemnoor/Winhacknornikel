from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


def _read_bool(name: str, default: str = "1") -> bool:
    raw = os.getenv(name, default).strip().lower()
    return raw not in {"0", "false", "no", "off"}


@dataclass(frozen=True)
class ValidationSettings:
    module_name: str = "validation"
    version: str = "1.0.0"
    use_real_validation: bool = field(default_factory=lambda: _read_bool("USE_REAL_VALIDATION", "1"))
    cache_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "VALIDATION_CACHE_DIR",
                str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "validation"),
            )
        )
    )
    auto_supported_threshold: float = field(default_factory=lambda: float(os.getenv("VALIDATION_AUTO_SUPPORTED_THRESHOLD", "85")))
    candidate_threshold: float = field(default_factory=lambda: float(os.getenv("VALIDATION_CANDIDATE_THRESHOLD", "70")))
    weak_threshold: float = field(default_factory=lambda: float(os.getenv("VALIDATION_WEAK_THRESHOLD", "55")))
    missing_threshold: float = field(default_factory=lambda: float(os.getenv("VALIDATION_MISSING_THRESHOLD", "40")))
