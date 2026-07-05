from __future__ import annotations

import re
from collections import Counter
from typing import Any


TOKEN_RE = re.compile(r"[A-Za-zА-Яа-я0-9_]+", re.UNICODE)


def normalize_text(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(str(value).strip().split())


def tokenize_text(value: str | None) -> list[str]:
    if not value:
        return []
    return [token.lower() for token in TOKEN_RE.findall(normalize_text(value))]


def unique(values: list[Any]) -> list[Any]:
    seen: set[str] = set()
    result: list[Any] = []
    for value in values:
        marker = repr(value)
        if marker in seen:
            continue
        seen.add(marker)
        result.append(value)
    return result


def count_by(values: list[str]) -> dict[str, int]:
    return dict(Counter(values))


def snippet_from_text(text: str | None, query_tokens: list[str], max_len: int = 140) -> str:
    cleaned = normalize_text(text)
    if not cleaned:
        return ""
    lowered = cleaned.lower()
    for token in query_tokens:
        position = lowered.find(token.lower())
        if position >= 0:
            start = max(0, position - 40)
            end = min(len(cleaned), position + len(token) + 80)
            return cleaned[start:end]
    return cleaned[:max_len]
