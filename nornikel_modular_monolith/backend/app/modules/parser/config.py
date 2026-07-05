from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


def _read_bool(name: str, default: str = "1") -> bool:
    raw = os.getenv(name, default).strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _read_paths(*names: str, fallback: list[Path]) -> list[Path]:
    paths: list[Path] = []
    for name in names:
        raw = os.getenv(name, "").strip()
        if not raw:
            continue
        for chunk in raw.replace(";", ",").split(","):
            chunk = chunk.strip()
            if chunk:
                paths.append(Path(chunk))
    return paths or fallback


@dataclass(frozen=True)
class ParserSettings:
    module_name: str = "parser"
    version: str = "1.0.0"
    use_real_parser: bool = field(default_factory=lambda: _read_bool("USE_REAL_PARSER", "1"))
    table_timeout_seconds: float = field(default_factory=lambda: float(os.getenv("PARSER_TABLE_TIMEOUT_SECONDS", "12")))
    cache_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "PARSER_CACHE_DIR",
                str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "parser"),
            )
        )
    )
    source_roots: list[Path] = field(
        default_factory=lambda: _read_paths(
            "PARSER_SOURCE_DIRS",
            "STORAGE_STORAGE_DIR",
            "DOCUMENTS_STORAGE_DIR",
            fallback=[
                Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "storage",
                Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "documents",
            ],
        )
    )
