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


def _read_backend(name: str, default: str = "auto") -> str:
    value = os.getenv(name, default).strip().lower()
    if value not in {"paddle", "tesseract", "auto", "mock"}:
        return default
    return value


@dataclass(frozen=True)
class OcrSettings:
    module_name: str = "ocr"
    version: str = "1.0.0"
    use_real_ocr: bool = field(default_factory=lambda: _read_bool("USE_REAL_OCR", "1"))
    backend: str = field(default_factory=lambda: _read_backend("OCR_BACKEND", "auto"))
    language: str = field(default_factory=lambda: os.getenv("OCR_LANG", "en").strip() or "en")
    ocr_version: str = field(default_factory=lambda: os.getenv("OCR_VERSION", "PP-OCRv5").strip() or "PP-OCRv5")
    cache_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "OCR_CACHE_DIR",
                str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "ocr"),
            )
        )
    )
    source_roots: list[Path] = field(
        default_factory=lambda: _read_paths(
            "OCR_SOURCE_DIRS",
            "STORAGE_STORAGE_DIR",
            "DOCUMENTS_STORAGE_DIR",
            "PARSER_CACHE_DIR",
            fallback=[
                Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "storage",
                Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "documents",
                Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "parser",
            ],
        )
    )
