from __future__ import annotations

import re
from typing import Any


WORD_RE = re.compile(r"[A-Za-zА-Яа-я0-9_]+", re.UNICODE)


def normalize_text(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(str(value).strip().split())


def tokenize_text(value: str | None) -> list[str]:
    if not value:
        return []
    return [token.lower() for token in WORD_RE.findall(normalize_text(value))]


def contains_any(tokens: list[str], keywords: set[str]) -> bool:
    return any(token in keywords for token in tokens)


def contains_phrase(text: str, phrases: list[str]) -> bool:
    lowered = text.lower()
    return any(phrase in lowered for phrase in phrases)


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
