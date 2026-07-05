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
class SlicerSettings:
    module_name: str = "slicer"
    version: str = "1.0.0"
    use_real_slicer: bool = field(default_factory=lambda: _read_bool("USE_REAL_SLICER", "1"))
    use_mock_ai_fallback: bool = field(default_factory=lambda: _read_bool("SLICER_USE_MOCK_AI", "1"))
    cache_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "SLICER_CACHE_DIR",
                str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "slicer"),
            )
        )
    )
    parser_roots: list[Path] = field(
        default_factory=lambda: _read_paths(
            "SLICER_PARSER_DIRS",
            "PARSER_CACHE_DIR",
            fallback=[Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "parser"],
        )
    )
    ocr_roots: list[Path] = field(
        default_factory=lambda: _read_paths(
            "SLICER_OCR_DIRS",
            "OCR_CACHE_DIR",
            fallback=[Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "ocr"],
        )
    )
