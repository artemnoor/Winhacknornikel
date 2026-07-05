"""Configuration for rag_gap_checker module."""
from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


def _read_bool(name: str, default: str = "1") -> bool:
    raw = os.getenv(name, default).strip().lower()
    return raw not in {"0", "false", "no", "off"}


@dataclass(frozen=True)
class GapCheckerSettings:
    module_name: str = "rag_gap_checker"
    version: str = "1.0.0"
    use_real_gap_checker: bool = field(default_factory=lambda: _read_bool("USE_REAL_GAP_CHECKER", "1"))

    cache_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "GAP_CHECKER_CACHE_DIR",
                str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "rag_gap_checker"),
            )
        )
    )

    # Score calibration thresholds (cosine similarity 0..1)
    high_threshold: float = field(default_factory=lambda: float(os.getenv("GAP_HIGH_THRESHOLD", "0.50")))
    medium_threshold: float = field(default_factory=lambda: float(os.getenv("GAP_MEDIUM_THRESHOLD", "0.30")))
    weak_threshold: float = field(default_factory=lambda: float(os.getenv("GAP_WEAK_THRESHOLD", "0.15")))

    # Max candidates per query
    max_candidates: int = field(default_factory=lambda: int(os.getenv("GAP_MAX_CANDIDATES", "10")))

    # Whether to create candidates for weak matches
    create_weak_candidates: bool = field(default_factory=lambda: _read_bool("GAP_CREATE_WEAK", "0"))

    # Text overlap threshold for matching RAG fragment to graph node (0..1)
    overlap_threshold: float = field(default_factory=lambda: float(os.getenv("GAP_OVERLAP_THRESHOLD", "0.30")))
