from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:  # optional dependency
    from rapidfuzz import fuzz, process
except Exception:  # pragma: no cover - fallback path
    fuzz = None
    process = None

try:  # optional dependency
    import pymorphy3
except Exception:  # pragma: no cover - fallback path
    pymorphy3 = None

try:  # optional dependency
    from pint import UnitRegistry
except Exception:  # pragma: no cover - fallback path
    UnitRegistry = None

try:  # optional dependency
    import yaml
except Exception:  # pragma: no cover - fallback path
    yaml = None


_SUBSCRIPT_TRANSLATION = str.maketrans({
    "₀": "0",
    "₁": "1",
    "₂": "2",
    "₃": "3",
    "₄": "4",
    "₅": "5",
    "₆": "6",
    "₇": "7",
    "₈": "8",
    "₉": "9",
})

_UNIT_ALIASES = {
    "mg/l": "milligram / liter",
    "mg per l": "milligram / liter",
    "mg l-1": "milligram / liter",
    "mg l^-1": "milligram / liter",
    "мг/л": "milligram / liter",
    "г/т": "gram / metric_ton",
    "g/t": "gram / metric_ton",
    "ppm": "part / million",
}


def load_structured_file(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() in {".yml", ".yaml"} and yaml is not None:
        loaded = yaml.safe_load(text)
        return loaded or {}
    return json.loads(text)


def normalize_text_value(value: str) -> str:
    value = unicodedata.normalize("NFKC", value)
    value = value.translate(_SUBSCRIPT_TRANSLATION)
    value = value.replace("ё", "е").replace("Ё", "Е")
    value = value.replace("–", "-").replace("—", "-").replace("−", "-")
    value = re.sub(r"\s+", " ", value).strip().lower()
    return value


def normalize_for_match(value: str) -> str:
    value = normalize_text_value(value)
    value = re.sub(r"[^\w\s/+-]", " ", value, flags=re.UNICODE)
    value = value.replace("_", " ")
    value = re.sub(r"\s+", " ", value).strip()
    return value


def normalize_unit_text(value: str) -> str:
    value = normalize_text_value(value)
    value = value.replace(" ", "")
    value = value.replace("l-1", "/l")
    value = value.replace("l^-1", "/l")
    value = value.replace("per", "/")
    value = value.replace("\\", "/")
    value = value.replace("·", "")
    value = value.replace("мг/л", "mg/l")
    return value


def guess_language(value: str, hint: str = "auto") -> str:
    if hint in {"ru", "en"}:
        return hint
    if re.search(r"[А-Яа-я]", value):
        return "ru"
    if re.search(r"[A-Za-z]", value):
        return "en"
    return "auto"


def lemmatize_russian_phrase(value: str) -> str:
    if pymorphy3 is None:
        return normalize_for_match(value)
    morph = _get_morph_analyzer()
    if morph is None:
        return normalize_for_match(value)
    tokens = re.findall(r"[А-Яа-яЁёA-Za-z0-9]+", value)
    lemmas: list[str] = []
    for token in tokens:
        if re.search(r"[А-Яа-яЁё]", token):
            lemmas.append(morph.parse(token)[0].normal_form)
        else:
            lemmas.append(token.lower())
    return " ".join(lemmas)


@lru_cache(maxsize=1)
def _get_morph_analyzer() -> Any | None:
    if pymorphy3 is None:
        return None
    return pymorphy3.MorphAnalyzer()


def best_fuzzy_score(query: str, choices: list[str]) -> tuple[str | None, float]:
    if not choices:
        return None, 0.0
    if process is not None and fuzz is not None:
        match = process.extractOne(query, choices, scorer=fuzz.token_sort_ratio)
        if match is None:
            return None, 0.0
        choice, score, _ = match
        return choice, float(score) / 100.0

    best_choice: str | None = None
    best_score = 0.0
    for choice in choices:
        score = _sequence_ratio(query, choice)
        if score > best_score:
            best_choice = choice
            best_score = score
    return best_choice, best_score


def _sequence_ratio(left: str, right: str) -> float:
    from difflib import SequenceMatcher

    return SequenceMatcher(None, left, right).ratio()


def create_unit_registry() -> Any:
    if UnitRegistry is None:
        return None
    return UnitRegistry(autoconvert_offset_to_baseunit=True)


@dataclass(frozen=True)
class MatchOutcome:
    canonical_id: str
    normalized_term: str
    term_type: str
    language: str
    confidence: float
    matched_rule: str
    matched_dictionary: str | None
    matched_alias: str | None
    aliases: list[str]
    synonyms: list[str]
    normalized_unit: str | None = None
    confidence_reason: str | None = None


def normalize_unit_candidate(value: str) -> tuple[str, str | None, str | None]:
    normalized = normalize_unit_text(value)
    if normalized in _UNIT_ALIASES:
        return _UNIT_ALIASES[normalized], normalized, "unit_alias"
    if normalized in {"mg/l", "mg/litre", "mg/liter"}:
        return "milligram / liter", normalized, "unit_alias"
    if normalized in {"g/t"}:
        return "gram / metric_ton", normalized, "unit_alias"
    if normalized in {"ppm"}:
        return "part / million", normalized, "unit_alias"

    if UnitRegistry is not None:
        registry = create_unit_registry()
        if registry is not None:
            try:
                parsed = registry.parse_units(normalized.replace(" ", ""))
                canonical = str(parsed)
                canonical = canonical.replace("milligram / liter", "milligram / liter")
                return canonical, normalized, "pint_parse"
            except Exception:
                pass
    return value.strip(), None, None


def combine_slice_text(text: str, slices: list[dict[str, Any]]) -> str:
    parts = [text]
    for item in slices:
        if not isinstance(item, dict):
            continue
        for key in ("title", "text"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                parts.append(value)
    return "\n".join(parts)


def clamp_confidence(value: float) -> float:
    return max(0.0, min(0.99, value))


def score_from_ratio(ratio: float, *, base: float = 0.55, scale: float = 0.4) -> float:
    return clamp_confidence(base + (ratio * scale))
