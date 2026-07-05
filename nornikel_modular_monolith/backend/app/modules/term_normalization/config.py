from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


def _read_bool(name: str, default: str = "1") -> bool:
    raw = os.getenv(name, default).strip().lower()
    return raw not in {"0", "false", "no", "off"}


@dataclass(frozen=True)
class TermNormalizationSettings:
    module_name: str = "term_normalization"
    version: str = "1.0.0"
    use_real_term_normalization: bool = field(default_factory=lambda: _read_bool("USE_REAL_TERM_NORMALIZATION", "1"))
    dictionaries_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "TERM_NORMALIZATION_DICTIONARIES_DIR",
                str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "term_normalization"),
            )
        )
    )
    fuzzy_mode_default: str = field(default_factory=lambda: os.getenv("TERM_NORMALIZATION_MODE", "balanced").strip().lower() or "balanced")
    fuzzy_threshold_strict: float = field(default_factory=lambda: float(os.getenv("TERM_NORMALIZATION_STRICT_THRESHOLD", "0.99")))
    fuzzy_threshold_balanced: float = field(default_factory=lambda: float(os.getenv("TERM_NORMALIZATION_BALANCED_THRESHOLD", "0.90")))
    fuzzy_threshold_fuzzy: float = field(default_factory=lambda: float(os.getenv("TERM_NORMALIZATION_FUZZY_THRESHOLD", "0.80")))
    built_in_data_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent / "data")
