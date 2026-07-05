"""Repository for rag_gap_checker — file-backed persistence for candidates."""
from __future__ import annotations

import json
from pathlib import Path
from threading import RLock
from typing import Any

from .schemas import CandidateFact


class GapCheckerRepository:
    def __init__(self, cache_dir: Path | str):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._candidates_file = self.cache_dir / "candidates.jsonl"

    def save_candidate(self, candidate: CandidateFact) -> CandidateFact:
        with self._lock:
            with self._candidates_file.open("a", encoding="utf-8") as f:
                f.write(candidate.model_dump_json() + "\n")
        return candidate

    def save_candidates(self, candidates: list[CandidateFact]) -> list[CandidateFact]:
        with self._lock:
            with self._candidates_file.open("a", encoding="utf-8") as f:
                for c in candidates:
                    f.write(c.model_dump_json() + "\n")
        return candidates

    def list_candidates(self, document_id: str | None = None) -> list[CandidateFact]:
        """List candidates, deduplicating by candidate_id (keeping latest version).

        Since save_candidates appends, the same candidate_id may appear multiple times
        (e.g. original + updated with exported=True). We keep only the latest version.
        """
        if not self._candidates_file.exists():
            return []
        # Read all, build index by candidate_id (later entries overwrite earlier)
        by_id: dict[str, CandidateFact] = {}
        with self._candidates_file.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    c = CandidateFact.model_validate_json(line)
                    if document_id and c.source_document_id != document_id:
                        continue
                    by_id[c.candidate_id] = c  # later overwrites earlier
                except Exception:
                    continue
        return list(by_id.values())

    def count(self) -> int:
        if not self._candidates_file.exists():
            return 0
        count = 0
        with self._candidates_file.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    count += 1
        return count
