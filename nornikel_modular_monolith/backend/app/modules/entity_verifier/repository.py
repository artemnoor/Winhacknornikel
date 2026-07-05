"""Entity Verifier repository — file-based cache + audit trail."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any


class EntityVerifierRepository:
    def __init__(self, cache_dir: str) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._cache_file = self.cache_dir / "verifier_cache.jsonl"
        self._audit_file = self.cache_dir / "audit_trail.jsonl"
        self._lock = RLock()
        self._cache: dict[str, dict[str, Any]] = {}
        self._load_cache()

    def _load_cache(self) -> None:
        if not self._cache_file.exists():
            return
        with self._lock:
            with self._cache_file.open("r", encoding="utf-8") as f:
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

    def cache_key(
        self,
        document_id: str,
        slice_id: str,
        entity_id: str,
        raw_text: str,
        context_hash: str,
        prompt_version: str,
    ) -> str:
        parts = [document_id, slice_id, entity_id, raw_text, context_hash, prompt_version]
        return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:32]

    def get_cached(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            return self._cache.get(key)

    def set_cached(self, key: str, result: dict[str, Any]) -> None:
        entry = {"key": key, "result": result, "cached_at": datetime.now(timezone.utc).isoformat()}
        with self._lock:
            self._cache[key] = entry
            with self._cache_file.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")

    def save_audit(self, audit_entry: dict[str, Any]) -> None:
        with self._lock:
            with self._audit_file.open("a", encoding="utf-8") as f:
                f.write(json.dumps(audit_entry, ensure_ascii=False, default=str) + "\n")

    def list_audit_entries(self, document_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        if not self._audit_file.exists():
            return entries
        with self._lock:
            with self._audit_file.open("r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                        if document_id is None or entry.get("document_id") == document_id:
                            entries.append(entry)
                    except Exception:
                        continue
        return entries[-limit:]

    def count(self) -> dict[str, int]:
        return {
            "cache_entries": len(self._cache),
            "audit_entries": sum(1 for _ in self._audit_file.open()) if self._audit_file.exists() else 0,
        }
