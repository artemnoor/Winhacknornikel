from __future__ import annotations

import re
from typing import Any


_NUMBER_RE = re.compile(r"\b\d+(?:[.,]\d+)?\b")
_UNIT_HINT_RE = re.compile(
    r"(?i)\b(?:mg/?l|g/?l|kg/?t|t/?h|ppm|ppb|%|pH|kpa|mpa|°c|c|pa|m3/h|m3|ml/l|l/t)\b"
)
_CONFLICT_RE = re.compile(r"(?i)\b(?:conflict|contradict|inconsistent|mismatch|oppos|disagree|not supported)\b")


def normalize_text(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", " ", value.strip()).lower()


def has_number_or_unit(value: str | None) -> bool:
    text = value or ""
    return bool(_NUMBER_RE.search(text) or _UNIT_HINT_RE.search(text))


def contains_conflict_markers(*values: str | None) -> bool:
    for value in values:
        if value and _CONFLICT_RE.search(value):
            return True
    return False


def confidence_level(score: float) -> str:
    if score >= 80:
        return "high"
    if score >= 55:
        return "medium"
    return "low"


def clamp_score(score: float) -> float:
    return max(0.0, min(100.0, round(score, 2)))


def unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def score_has_penalty(score_breakdown: dict[str, Any] | None) -> bool:
    if not score_breakdown:
        return False
    for key in ("conflict", "penalty", "missing_provenance", "missing_evidence"):
        value = score_breakdown.get(key)
        if isinstance(value, (int, float)) and value > 0:
            return True
    return False
