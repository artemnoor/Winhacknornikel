from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

try:
    import yaml  # type: ignore
except Exception:  # pragma: no cover - optional dependency fallback
    yaml = None


SENTENCE_RE = re.compile(r"[^.!?\n;]+[.!?\n;]*", re.UNICODE)
TOKEN_RE = re.compile(r"\b[\w\-/.%°₂²]+\b", re.UNICODE)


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


def normalize_key(text: str | None) -> str:
    if not text:
        return ""
    text = normalize_text(text)
    text = text.replace("_", " ")
    text = re.sub(r"[^\w\s\-/+.%°]", " ", text, flags=re.UNICODE)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def split_sentences(text: str) -> list[str]:
    text = text.strip()
    if not text:
        return []
    parts = [part.strip() for part in SENTENCE_RE.findall(text)]
    return [part for part in parts if part]


def extract_token_spans(text: str) -> list[tuple[str, int, int]]:
    return [(match.group(0), match.start(), match.end()) for match in TOKEN_RE.finditer(text)]


def choose_excerpt(text: str, spans: list[tuple[int, int]], padding: int = 40) -> str:
    if not text:
        return ""
    if not spans:
        return text[:240]
    start = max(0, min(span[0] for span in spans) - padding)
    end = min(len(text), max(span[1] for span in spans) + padding)
    return text[start:end].strip()


def contains_any(text: str, needles: Iterable[str]) -> bool:
    normalized = normalize_text(text)
    return any(normalize_text(needle) in normalized for needle in needles if needle)


@dataclass(frozen=True)
class RelationRuleDefinition:
    relation_type: str
    source_types: list[str]
    target_types: list[str]
    trigger_keywords: list[str]
    extraction_method: str = "rule"
    confidence_base: float = 0.78
    description: str | None = None

