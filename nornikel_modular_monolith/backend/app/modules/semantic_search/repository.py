from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Any, Iterable

from .schemas import SemanticSearchDocumentRecord, SemanticSearchItemInput


class SemanticSearchDocumentNotFoundError(KeyError):
    pass


@dataclass(frozen=True)
class SemanticSearchStorePaths:
    root: Path
    documents: Path
    embedding_cache: Path


class SemanticSearchRepository:
    def __init__(self, cache_dir: Path | str) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._paths = SemanticSearchStorePaths(
            root=self.cache_dir,
            documents=self.cache_dir / "semantic_documents.json",
            embedding_cache=self.cache_dir / "embedding_cache.json",
        )
        self._documents: dict[str, dict[str, Any]] = self._load_json(self._paths.documents)
        self._embedding_cache: dict[str, list[float]] = self._load_embedding_cache(self._paths.embedding_cache)

    def save_document(self, record: SemanticSearchDocumentRecord) -> SemanticSearchDocumentRecord:
        with self._lock:
            self._documents[record.document_id] = record.model_dump(mode="json")
            self._persist_json(self._paths.documents, self._documents)
        return record

    def get_document(self, document_id: str) -> SemanticSearchDocumentRecord:
        raw = self._documents.get(document_id)
        if raw is None:
            raise SemanticSearchDocumentNotFoundError(document_id)
        return SemanticSearchDocumentRecord.model_validate(raw)

    def list_documents(self) -> list[SemanticSearchDocumentRecord]:
        return [SemanticSearchDocumentRecord.model_validate(raw) for raw in self._documents.values()]

    def iter_indexed_items(self) -> Iterable[tuple[str, SemanticSearchItemInput, list[float]]]:
        for document_id, raw in self._documents.items():
            record = SemanticSearchDocumentRecord.model_validate(raw)
            for item in record.results:
                yield document_id, item, list(record.vectors.get(item.result_id, []))

    def count(self) -> dict[str, Any]:
        documents = self.list_documents()
        by_result_type: dict[str, int] = {}
        by_status: dict[str, int] = {}
        results_count = 0
        vectors_count = 0
        for document in documents:
            results_count += document.results_count or len(document.results)
            for key, value in document.by_result_type.items():
                by_result_type[key] = by_result_type.get(key, 0) + int(value or 0)
            for key, value in document.by_status.items():
                by_status[key] = by_status.get(key, 0) + int(value or 0)
            vectors_count += len(document.vectors)
        return {
            "documents": len(documents),
            "results": results_count,
            "vectors": vectors_count,
            "by_result_type": by_result_type,
            "by_status": by_status,
            "embedding_cache": len(self._embedding_cache),
        }

    def get_cached_embedding(self, cache_key: str) -> list[float] | None:
        cached = self._embedding_cache.get(cache_key)
        return list(cached) if cached is not None else None

    def set_cached_embedding(self, cache_key: str, vector: list[float]) -> None:
        with self._lock:
            self._embedding_cache[cache_key] = list(vector)
            self._persist_json(self._paths.embedding_cache, self._embedding_cache)

    def _load_json(self, path: Path) -> dict[str, dict[str, Any]]:
        if not path.exists():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        if not isinstance(raw, dict):
            return {}
        return {str(key): value for key, value in raw.items() if isinstance(value, dict)}

    def _load_embedding_cache(self, path: Path) -> dict[str, list[float]]:
        if not path.exists():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        if not isinstance(raw, dict):
            return {}
        cache: dict[str, list[float]] = {}
        for key, value in raw.items():
            if isinstance(value, list):
                cache[str(key)] = [float(item) for item in value]
        return cache

    def _persist_json(self, path: Path, data: dict[str, Any]) -> None:
        path.write_text(json.dumps(data, ensure_ascii=False, default=str, indent=2), encoding="utf-8")
