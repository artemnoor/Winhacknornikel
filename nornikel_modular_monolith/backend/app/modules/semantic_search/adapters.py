from __future__ import annotations

import hashlib
import math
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


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if not left_norm or not right_norm:
        return 0.0
    return dot / (left_norm * right_norm)


def scale_similarity(value: float) -> float:
    return round(max(0.0, min(100.0, value * 100.0)), 4)


def hash_text(value: str) -> str:
    return hashlib.sha1(normalize_text(value).encode("utf-8")).hexdigest()


def lexical_embedding(value: str, dimension: int = 384) -> list[float]:
    tokens = tokenize_text(value)
    vector = [0.0] * dimension
    if not tokens:
        return vector
    for token in tokens:
        index = int(hashlib.md5(token.encode("utf-8")).hexdigest(), 16) % dimension
        vector[index] += 1.0
    norm = math.sqrt(sum(component * component for component in vector))
    if not norm:
        return vector
    return [component / norm for component in vector]


def preview_text(text: str | None, query_tokens: list[str], max_len: int = 160) -> str:
    cleaned = normalize_text(text)
    if not cleaned:
        return ""
    lowered = cleaned.lower()
    for token in query_tokens:
        index = lowered.find(token.lower())
        if index >= 0:
            start = max(0, index - 50)
            end = min(len(cleaned), index + len(token) + 90)
            return cleaned[start:end]
    return cleaned[:max_len]


def summarize_similarity(query_tokens: list[str], item_tokens: list[str], semantic_score: float, backend: str) -> str:
    shared = sorted(set(query_tokens).intersection(item_tokens))
    if shared:
        return f"{backend} similarity matched shared concepts: {', '.join(shared[:5])}."
    if backend == "sentence-transformers":
        return "Semantic similarity was derived from the multilingual embedding model and nearest vector neighbors."
    return "Lexical fallback used normalized token overlap and approximate vector similarity."
