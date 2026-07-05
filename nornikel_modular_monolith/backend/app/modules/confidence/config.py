from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


def _read_bool(name: str, default: str = "1") -> bool:
    raw = os.getenv(name, default).strip().lower()
    return raw not in {"0", "false", "no", "off"}


@dataclass(frozen=True)
class ConfidenceSettings:
    module_name: str = "confidence"
    version: str = "1.0.0"
    use_real_confidence: bool = field(default_factory=lambda: _read_bool("USE_REAL_CONFIDENCE", "1"))
    cache_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "CONFIDENCE_CACHE_DIR",
                str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "confidence"),
            )
        )
    )
    max_items_per_document: int = field(default_factory=lambda: int(os.getenv("CONFIDENCE_MAX_ITEMS_PER_DOCUMENT", "400")))
    provenance_weight: float = field(default_factory=lambda: float(os.getenv("CONFIDENCE_PROVENANCE_WEIGHT", "15")))
    canonical_weight: float = field(default_factory=lambda: float(os.getenv("CONFIDENCE_CANONICAL_WEIGHT", "15")))
    extraction_weight: float = field(default_factory=lambda: float(os.getenv("CONFIDENCE_EXTRACTION_WEIGHT", "12")))
    text_quality_weight: float = field(default_factory=lambda: float(os.getenv("CONFIDENCE_TEXT_QUALITY_WEIGHT", "10")))
    proximity_weight: float = field(default_factory=lambda: float(os.getenv("CONFIDENCE_PROXIMITY_WEIGHT", "10")))
    numbers_weight: float = field(default_factory=lambda: float(os.getenv("CONFIDENCE_NUMBERS_WEIGHT", "8")))
    conflict_penalty: float = field(default_factory=lambda: float(os.getenv("CONFIDENCE_CONFLICT_PENALTY", "15")))

