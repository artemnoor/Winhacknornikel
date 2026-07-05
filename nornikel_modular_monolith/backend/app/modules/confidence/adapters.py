from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable

try:
    import yaml  # type: ignore
except Exception:  # pragma: no cover - optional dependency fallback
    yaml = None


UNIT_RE = re.compile(r"\b\d+(?:[.,]\d+)?\s?(?:mg/?l|mg\s*l-1|g/?l|kg/?t|t/?h|°c|kpa|mpa|pa|%|ppm|ppb)\b", re.IGNORECASE)
NUMBER_RE = re.compile(r"\b\d+(?:[.,]\d+)?\b")


def load_structured_file(path: Path) -> dict[str, Any] | None:
    try:
        raw = path.read_text(encoding="utf-8")
    except Exception:
        return None

    if path.suffix.lower() == ".json":
        try:
            payload = json.loads(raw)
        except Exception:
            return None
        return payload if isinstance(payload, dict) else None

    if path.suffix.lower() in {".yml", ".yaml"} and yaml is not None:
        try:
            payload = yaml.safe_load(raw)
        except Exception:
            return None
        return payload if isinstance(payload, dict) else None

    return None


def normalize_text(text: str | None) -> str:
    if not text:
        return ""
    text = text.replace("ё", "е").replace("Ё", "Е").replace("₂", "2").replace("²", "2")
    text = text.lower()
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def has_number_or_unit(text: str | None) -> bool:
    if not text:
        return False
    return bool(NUMBER_RE.search(text) or UNIT_RE.search(text))


def text_contains_span(source_text: str | None, span: str | None) -> bool:
    if not source_text or not span:
        return False
    return normalize_text(span) in normalize_text(source_text)


def estimate_proximity(source_start: int | None, target_start: int | None) -> float:
    if source_start is None or target_start is None:
        return 0.0
    distance = abs(source_start - target_start)
    if distance <= 15:
        return 10.0
    if distance <= 40:
        return 7.0
    if distance <= 80:
        return 4.0
    if distance <= 150:
        return 2.0
    return 0.0


def confidence_level(score: float) -> str:
    if score >= 75:
        return "high"
    if score >= 60:
        return "medium"
    return "low"


def clamp_score(score: float) -> float:
    return max(0.0, min(score, 100.0))


def unique_by(items: Iterable[dict[str, Any]], key_name: str) -> list[dict[str, Any]]:
    seen: set[Any] = set()
    output: list[dict[str, Any]] = []
    for item in items:
        if isinstance(item, dict):
            key = item.get(key_name)
        else:
            key = getattr(item, key_name, None)
        if key in seen:
            continue
        seen.add(key)
        output.append(item)
    return output
