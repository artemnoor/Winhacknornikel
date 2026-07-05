from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


def _read_bool(name: str, default: str = "1") -> bool:
    raw = os.getenv(name, default).strip().lower()
    return raw not in {"0", "false", "no", "off"}


@dataclass(frozen=True)
class EntitiesSettings:
    module_name: str = "entities"
    version: str = "1.0.0"
    use_real_entities: bool = field(default_factory=lambda: _read_bool("USE_REAL_ENTITIES", "1"))
    cache_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "ENTITIES_CACHE_DIR",
                str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "entities"),
            )
        )
    )
    dictionaries_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "ENTITIES_DICTIONARIES_DIR",
                str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "entities_dicts"),
            )
        )
    )
    built_in_data_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent / "data")
    nlp_backend: str = field(default_factory=lambda: os.getenv("ENTITIES_NLP_BACKEND", "auto").strip().lower() or "auto")
    spacy_model: str = field(default_factory=lambda: os.getenv("ENTITIES_SPACY_MODEL", "").strip())
    fuzzy_threshold: int = field(default_factory=lambda: int(os.getenv("ENTITIES_FUZZY_THRESHOLD", "92")))
    max_matches_per_slice: int = field(default_factory=lambda: int(os.getenv("ENTITIES_MAX_MATCHES_PER_SLICE", "50")))

