from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


def _read_bool(name: str, default: str = "1") -> bool:
    raw = os.getenv(name, default).strip().lower()
    return raw not in {"0", "false", "no", "off"}


@dataclass(frozen=True)
class RelationsSettings:
    module_name: str = "relations"
    version: str = "1.0.0"
    use_real_relations: bool = field(default_factory=lambda: _read_bool("USE_REAL_RELATIONS", "1"))
    cache_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "RELATIONS_CACHE_DIR",
                str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "relations"),
            )
        )
    )
    rules_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "RELATIONS_RULES_DIR",
                str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "relations_rules"),
            )
        )
    )
    built_in_rules_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent / "data")
    max_relations_per_slice: int = field(default_factory=lambda: int(os.getenv("RELATIONS_MAX_RELATIONS_PER_SLICE", "32")))
    proximity_window_chars: int = field(default_factory=lambda: int(os.getenv("RELATIONS_PROXIMITY_WINDOW_CHARS", "180")))
    allow_table_extraction: bool = field(default_factory=lambda: _read_bool("RELATIONS_ALLOW_TABLE_EXTRACTION", "1"))
    allow_normalized_term_boost: bool = field(default_factory=lambda: _read_bool("RELATIONS_ALLOW_NORMALIZED_TERM_BOOST", "1"))
    # Cap entities per slice to avoid O(n²) blowup in relation extraction.
    # Default 25 → 300 pairs/slice max (was unbounded, causing 1225+ pairs/slice).
    # Quality is preserved because we keep top-confidence entities.
    max_entities_per_slice: int = field(default_factory=lambda: int(os.getenv("RELATIONS_MAX_ENTITIES_PER_SLICE", "25")))

