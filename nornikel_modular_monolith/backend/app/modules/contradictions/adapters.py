from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


_NUMBER_UNIT_RE = re.compile(
    r"(?i)\b(?P<field>[a-zа-яё%°]+)?\s*(?P<value>\d+(?:[.,]\d+)?)\s*(?P<unit>mg/?l|g/?l|kg/?t|t/?h|ppm|ppb|%|pH|kpa|mpa|°c|c|pa|m3/h|m3|ml/l|l/t)?\b"
)
_OPPOSITES = [
    # English
    ("increased", "decreased"),
    ("increase", "decrease"),
    ("higher", "lower"),
    ("improved", "worsened"),
    ("improves", "worsens"),
    ("positive", "negative"),
    ("present", "absent"),
    ("gain", "loss"),
    ("rise", "fall"),
    ("rises", "falls"),
    ("rising", "falling"),
    ("accelerates", "slows"),
    ("accelerated", "slowed"),
    ("dissolves", "precipitates"),
    ("dissolved", "precipitated"),
    ("melts", "freezes"),
    # Russian
    ("возрастает", "убывает"),
    ("возрос", "убыл"),
    ("увеличивается", "уменьшается"),
    ("увеличился", "уменьшился"),
    ("повышается", "понижается"),
    ("повысился", "понизился"),
    ("растёт", "падает"),
    ("рос", "падал"),
    ("рост", "падение"),
    ("улучшается", "ухудшается"),
    ("улучшился", "ухудшился"),
    ("положительный", "отрицательный"),
    ("присутствует", "отсутствует"),
    ("растворяется", "выпадает в осадок"),
    ("растворяется", "осаждается"),
    ("плавится", "кристаллизуется"),
    ("образуется", "разрушается"),
    ("нагревается", "охлаждается"),
    ("выше", "ниже"),
    ("больше", "меньше"),
    ("интенсивнее", "слабее"),
]


@dataclass(frozen=True)
class ParsedSignal:
    item_id: str
    item_type: str
    entity_type: str | None
    relation_type: str | None
    canonical_id: str | None
    normalized_text: str
    raw_text: str
    evidence_text: str
    source_document_id: str | None
    slice_id: str | None
    page: int | None
    confidence: float
    confidence_reason: str | None
    extraction_method: str | None
    status: str | None
    source_item_ids: list[str]
    target_item_ids: list[str]
    validation_status: str | None = None


def normalize_text(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", " ", value.strip()).lower()


def extract_numeric_signature(text: str | None) -> dict[str, Any] | None:
    if not text:
        return None
    match = _NUMBER_UNIT_RE.search(text)
    if not match:
        return None
    field = normalize_text(match.group("field") or "")
    value = match.group("value").replace(",", ".")
    unit = normalize_text(match.group("unit") or "")
    return {"field": field, "value": value, "unit": unit}


def is_opposite_claim(left: str | None, right: str | None) -> bool:
    """Check if two texts contain opposite keywords.

    Uses word-boundary matching to avoid false substring matches like
    "выше" matching inside "повышенной" or "ниже" inside "понизился".
    """
    left_text = normalize_text(left)
    right_text = normalize_text(right)
    if not left_text or not right_text:
        return False
    for a, b in _OPPOSITES:
        a_in_left = _word_in(a, left_text)
        b_in_right = _word_in(b, right_text)
        b_in_left = _word_in(b, left_text)
        a_in_right = _word_in(a, right_text)
        if (a_in_left and b_in_right) or (b_in_left and a_in_right):
            return True
    return False


def _word_in(word: str, text: str) -> bool:
    """Check if `word` appears in `text` as a whole word (word-boundary match).

    For Cyrillic, uses regex with \\b which respects Unicode word boundaries.
    For very short words (<=3 chars), requires surrounding whitespace/punctuation
    to avoid matching inside common words.
    """
    if not word or not text:
        return False
    # Use regex with word boundaries
    # re.escape handles special chars; \b works for both Latin and Cyrillic in Python 3
    try:
        pattern = r'\b' + re.escape(word) + r'\b'
        return re.search(pattern, text, re.IGNORECASE | re.UNICODE) is not None
    except re.error:
        return word in text


def unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def clamp_score(score: float) -> float:
    return max(0.0, min(100.0, round(score, 2)))


def confidence_level(score: float) -> str:
    if score >= 80:
        return "high"
    if score >= 55:
        return "medium"
    return "low"


def severity_from_confidence(score: float, signal_count: int = 2) -> str:
    if score >= 80 or signal_count >= 4:
        return "high"
    if score >= 55 or signal_count == 3:
        return "medium"
    return "low"
