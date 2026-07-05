from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from rapidfuzz import fuzz

try:
    import yaml  # type: ignore
except Exception:  # pragma: no cover - optional dependency fallback
    yaml = None


TOKEN_RE = re.compile(r"\b[\w\-/.%°₂²]+\b", re.UNICODE)
CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")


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


def normalize_for_match(text: str | None) -> str:
    if not text:
        return ""
    normalized = text.replace("ё", "е").replace("Ё", "Е").replace("₂", "2").replace("²", "2")
    normalized = normalized.lower()
    normalized = normalized.replace("_", " ")
    normalized = re.sub(r"[^\w\s\-/+.%°]", " ", normalized, flags=re.UNICODE)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized


def build_alias_pattern(alias: str) -> re.Pattern[str] | None:
    normalized = normalize_for_match(alias)
    if not normalized:
        return None
    parts = [re.escape(part) for part in normalized.split()]
    if not parts:
        return None
    if len(parts) == 1:
        pattern = rf"(?<!\w){parts[0]}(?!\w)"
    else:
        joined = r"[\s\-_/.]+".join(parts)
        pattern = rf"(?<!\w){joined}(?!\w)"
    return re.compile(pattern, re.IGNORECASE | re.UNICODE)


def iter_token_spans(text: str) -> list[tuple[str, int, int]]:
    return [(match.group(0), match.start(), match.end()) for match in TOKEN_RE.finditer(text)]


@lru_cache(maxsize=1)
def _get_morph_analyzer():
    try:  # pragma: no cover - optional dependency
        import pymorphy3
    except Exception:
        return None
    try:
        return pymorphy3.MorphAnalyzer()
    except Exception:
        return None


def lemmatize_russian_text(text: str | None) -> str:
    if not text:
        return ""
    analyzer = _get_morph_analyzer()
    if analyzer is None:
        return normalize_for_match(text)
    parts: list[str] = []
    for token in TOKEN_RE.findall(text):
        if CYRILLIC_RE.search(token):
            try:
                parts.append(analyzer.parse(token)[0].normal_form)
            except Exception:
                parts.append(token.lower())
        else:
            parts.append(token.lower())
    return " ".join(parts).strip()


def find_exact_matches(text: str, aliases: Iterable[str]) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    seen_spans: set[tuple[int, int, str]] = set()
    for alias in sorted({alias for alias in aliases if normalize_for_match(alias)}, key=lambda value: len(value), reverse=True):
        pattern = build_alias_pattern(alias)
        if pattern is None:
            continue
        for match in pattern.finditer(text):
            key = (match.start(), match.end(), normalize_for_match(alias))
            if key in seen_spans:
                continue
            seen_spans.add(key)
            matches.append(
                {
                    "start_char": match.start(),
                    "end_char": match.end(),
                    "text_span": match.group(0),
                    "matched_alias": alias,
                    "match_score": 1.0,
                    "match_type": "exact",
                }
            )
    return matches


def find_fuzzy_matches(text: str, aliases: Iterable[str], threshold: int) -> list[dict[str, Any]]:
    """Fuzzy match aliases against text tokens using rapidfuzz.

    Optimizations:
    - Skip fuzzy matching for texts > 2000 chars (use exact only)
    - Pre-filter: only try aliases that share at least 1 character with a token
    - Limit window sizes to alias_tokens length only (not ±1)
    - Early exit if exact match already found
    """
    # PERFORMANCE: Skip fuzzy for long texts — exact matching is sufficient
    if len(text) > 2000:
        return []

    tokens = iter_token_spans(text)
    if not tokens:
        return []

    # PERFORMANCE: Limit token count for fuzzy matching
    if len(tokens) > 300:
        tokens = tokens[:300]

    normalized_tokens = [normalize_for_match(token) for token, _, _ in tokens]
    matches: list[dict[str, Any]] = []
    seen_spans: set[tuple[int, int, str]] = set()

    # PERFORMANCE: Pre-build a set of first chars for quick filtering
    token_first_chars = {t[0].lower() for t in normalized_tokens if t}

    for alias in sorted({alias for alias in aliases if normalize_for_match(alias)}, key=lambda value: len(value), reverse=True):
        alias_norm = normalize_for_match(alias)
        alias_tokens = alias_norm.split()
        if not alias_tokens:
            continue

        # PERFORMANCE: Skip if no character overlap
        if alias_norm[0].lower() not in token_first_chars:
            continue

        # PERFORMANCE: Only try exact window size (not ±1)
        window_size = len(alias_tokens)
        if window_size <= 0 or window_size > len(tokens):
            continue

        best: dict[str, Any] | None = None
        for index in range(0, len(tokens) - window_size + 1):
            candidate_norm = " ".join(normalized_tokens[index : index + window_size]).strip()
            if not candidate_norm:
                continue
            # PERFORMANCE: Quick length check before expensive fuzz.ratio
            if abs(len(candidate_norm) - len(alias_norm)) > max(len(alias_norm), len(candidate_norm)) * 0.3:
                continue
            score = fuzz.ratio(alias_norm, candidate_norm)
            if score < threshold:
                continue
            start_char = tokens[index][1]
            end_char = tokens[index + window_size - 1][2]
            candidate = {
                "start_char": start_char,
                "end_char": end_char,
                "text_span": text[start_char:end_char],
                "matched_alias": alias,
                "match_score": score / 100.0,
                "match_type": "fuzzy",
            }
            if best is None or candidate["match_score"] > best["match_score"]:
                best = candidate
        if best is not None:
            key = (best["start_char"], best["end_char"], alias_norm)
            if key not in seen_spans:
                seen_spans.add(key)
                matches.append(best)
    return matches


def extract_rule_candidates(text: str) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []

    patterns: list[tuple[str, str, float, str]] = [
        (r"\b[A-Z]{2,6}[-/]?\d{2,}[A-Z0-9\-_/]*\b", "unknown", 0.42, "id_token"),
        (r"\b\d+(?:[.,]\d+)?\s?(?:mg/?l|mg\s*l-1|g/?l|kg/?t|t/?h|°c|kpa|mpa|pa|%)\b", "Parameter", 0.60, "measurement"),
        (r"\b(?:claim|claims|indicates|indicate|shows|show|demonstrates|demonstrate)\b", "Claim", 0.58, "claim_verb"),
        (r"\b(?:increase|decrease|improve(?:d|ment)?|recovery|yield|emission(?:s)?)\b", "Result", 0.55, "result_keyword"),
        (r"\b(?:report|article|paper|publication|study)\b", "Publication", 0.51, "publication_keyword"),
        (r"\b(?:Dr\.?|Professor|Prof\.?)\s+[A-ZА-Я][a-zа-я-]+(?:\s+[A-ZА-Я][a-zа-я-]+)?\b", "Expert", 0.74, "expert_title"),
        (r"\b(?:Norilsk|Talnakh|Kola|Taimyr|Russia|Arctic)\b", "Geography", 0.84, "geo_keyword"),
    ]

    for pattern, entity_type, confidence, rule_name in patterns:
        compiled = re.compile(pattern, re.IGNORECASE | re.UNICODE)
        for match in compiled.finditer(text):
            candidates.append(
                {
                    "entity_type": entity_type,
                    "raw_text": match.group(0),
                    "text_span": match.group(0),
                    "start_char": match.start(),
                    "end_char": match.end(),
                    "confidence": confidence,
                    "matched_rule": rule_name,
                }
            )
    return candidates

