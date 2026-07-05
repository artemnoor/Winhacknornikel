from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path


def _read_bool(name: str, default: str = "1") -> bool:
    raw = os.getenv(name, default).strip().lower()
    return raw not in {"0", "false", "no", "off"}


@dataclass(frozen=True)
class StorageSettings:
    module_name: str = "storage"
    version: str = "1.0.0"
    use_real_storage: bool = _read_bool("USE_REAL_STORAGE", "1")
    storage_dir: Path = Path(
        os.getenv(
            "STORAGE_STORAGE_DIR",
            str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "storage"),
        )
    )

