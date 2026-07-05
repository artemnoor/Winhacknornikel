"""Relation Learning Store — stores expert-approved relation examples + cache.

When an expert confirms a relation, the example is saved to:
  data/relation_learning/approved_relation_examples.jsonl

New candidate relations are compared against approved examples via:
  - Source/target type compatibility
  - Context similarity (TF-IDF cosine)
  - Relation type match

This makes the system gradually better at relation extraction.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any


class RelationLearningStore:
    def __init__(self, data_dir: str = "/home/z/my-project/nornikel_modular_monolith/data/relation_learning") -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.examples_file = self.data_dir / "approved_relation_examples.jsonl"
        self.cache_file = self.data_dir / "relation_cache.jsonl"
        self._lock = RLock()
        self._examples: list[dict[str, Any]] = []
        self._cache: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        # Load approved examples
        if self.examples_file.exists():
            with self._lock:
                with self.examples_file.open("r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            self._examples.append(json.loads(line))
                        except Exception:
                            continue

        # Load cache
        if self.cache_file.exists():
            with self._lock:
                with self.cache_file.open("r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            entry = json.loads(line)
                            key = entry.get("key")
                            if key:
                                self._cache[key] = entry
                        except Exception:
                            continue

    def add_approved_example(
        self,
        relation_type: str,
        source_type: str,
        target_type: str,
        context_text: str,
        evidence_text: str,
        confidence: float,
        source_entity_id: str = "",
        target_entity_id: str = "",
        document_id: str = "",
    ) -> str:
        """Add an expert-approved relation example."""
        example_id = hashlib.sha256(
            f"{relation_type}|{source_type}|{target_type}|{context_text[:100]}".encode()
        ).hexdigest()[:16]

        example = {
            "example_id": example_id,
            "relation_type": relation_type,
            "source_type": source_type,
            "target_type": target_type,
            "context_text": context_text[:500],
            "evidence_text": evidence_text[:300],
            "confidence": confidence,
            "source_entity_id": source_entity_id,
            "target_entity_id": target_entity_id,
            "document_id": document_id,
            "approved_at": datetime.now(timezone.utc).isoformat(),
        }

        with self._lock:
            # Check if already exists
            if any(e.get("example_id") == example_id for e in self._examples):
                return example_id
            self._examples.append(example)
            with self.examples_file.open("a", encoding="utf-8") as f:
                f.write(json.dumps(example, ensure_ascii=False, default=str) + "\n")

        return example_id

    def find_similar_examples(
        self,
        relation_type: str,
        source_type: str,
        target_type: str,
        context_text: str,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Find similar approved examples for a candidate relation."""
        # Simple matching: same relation_type + compatible types + context overlap
        context_words = set(context_text.lower().split()[:20])

        scored: list[tuple[float, dict]] = []
        for ex in self._examples:
            if ex.get("relation_type") != relation_type:
                continue
            if ex.get("source_type") != source_type:
                continue
            if ex.get("target_type") != target_type:
                continue

            # Context overlap (Jaccard similarity)
            ex_words = set(ex.get("context_text", "").lower().split()[:20])
            if not context_words or not ex_words:
                continue
            intersection = len(context_words & ex_words)
            union = len(context_words | ex_words)
            score = intersection / union if union > 0 else 0

            if score > 0:
                scored.append((score, ex))

        scored.sort(key=lambda x: -x[0])
        return [ex for _, ex in scored[:limit]]

    def cache_key(
        self,
        document_id: str,
        slice_id: str,
        source_entity_id: str,
        target_entity_id: str,
        context_hash: str,
        schema_version: str,
    ) -> str:
        parts = [document_id, slice_id, source_entity_id, target_entity_id, context_hash, schema_version]
        return hashlib.sha256("|".join(parts).encode()).hexdigest()[:32]

    def get_cached(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            return self._cache.get(key)

    def set_cached(self, key: str, result: dict[str, Any]) -> None:
        entry = {"key": key, "result": result, "cached_at": datetime.now(timezone.utc).isoformat()}
        with self._lock:
            self._cache[key] = entry
            with self.cache_file.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")

    def stats(self) -> dict[str, Any]:
        return {
            "approved_examples": len(self._examples),
            "cache_entries": len(self._cache),
            "examples_file": str(self.examples_file),
            "cache_file": str(self.cache_file),
        }
