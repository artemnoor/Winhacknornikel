from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Any

from .adapters import tokenize_text
from .schemas import SearchDocumentRecord, SearchItemInput


class SearchDocumentNotFoundError(KeyError):
    pass


@dataclass(frozen=True)
class SearchStorePaths:
    root: Path
    index: Path


class SearchRepository:
    def __init__(self, cache_dir: Path | str) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._index_path = self.cache_dir / "search_index.json"
        self._documents: dict[str, dict[str, Any]] = self._load_store()
        self._inverted_index: dict[str, list[dict[str, str]]] = {}
        self._rebuild_inverted_index()

    def save_document(self, record: SearchDocumentRecord) -> SearchDocumentRecord:
        with self._lock:
            self._documents[record.document_id] = record.model_dump(mode="json")
            self._persist()
            self._rebuild_inverted_index()
        return record

    def get_document(self, document_id: str) -> SearchDocumentRecord:
        raw = self._documents.get(document_id)
        if raw is None:
            raise SearchDocumentNotFoundError(document_id)
        return SearchDocumentRecord.model_validate(raw)

    def list_documents(self) -> list[SearchDocumentRecord]:
        return [SearchDocumentRecord.model_validate(raw) for raw in self._documents.values()]

    def list_items(self) -> list[tuple[str, SearchItemInput]]:
        items: list[tuple[str, SearchItemInput]] = []
        for document_id, raw in self._documents.items():
            record = SearchDocumentRecord.model_validate(raw)
            for item in record.results:
                items.append((document_id, item))
        return items

    def count(self) -> dict[str, Any]:
        documents = self.list_documents()
        by_result_type: Counter[str] = Counter()
        by_status: Counter[str] = Counter()
        by_source: Counter[str] = Counter()
        results_count = 0
        indexed_terms = 0
        for document in documents:
            results_count += document.results_count or len(document.results)
            by_result_type.update(document.by_result_type)
            by_status.update(document.by_status)
            for item in document.results:
                if item.source:
                    by_source[item.source] += 1
                indexed_terms += len(self._item_terms(item))
        return {
            "documents": len(documents),
            "results": results_count,
            "by_result_type": dict(by_result_type),
            "by_status": dict(by_status),
            "by_source": dict(by_source),
            "indexed_terms": indexed_terms,
        }

    def query_candidates(self, tokens: list[str]) -> list[tuple[str, SearchItemInput]]:
        if not tokens:
            return self.list_items()
        candidate_keys: set[tuple[str, str]] = set()
        for token in tokens:
            for posting in self._inverted_index.get(token, []):
                candidate_keys.add((posting["document_id"], posting["result_id"]))
        candidates: list[tuple[str, SearchItemInput]] = []
        for document_id, item in self.list_items():
            if (document_id, item.result_id) in candidate_keys:
                candidates.append((document_id, item))
        return candidates

    def _persist(self) -> None:
        self._index_path.write_text(json.dumps(self._documents, ensure_ascii=False, default=str, indent=2), encoding="utf-8")

    def _load_store(self) -> dict[str, dict[str, Any]]:
        if not self._index_path.exists():
            return {}
        try:
            raw = json.loads(self._index_path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        if not isinstance(raw, dict):
            return {}
        return {str(key): value for key, value in raw.items() if isinstance(value, dict)}

    def _rebuild_inverted_index(self) -> None:
        inverted: dict[str, list[dict[str, str]]] = defaultdict(list)
        for document_id, raw in self._documents.items():
            record = SearchDocumentRecord.model_validate(raw)
            for item in record.results:
                for token in self._item_terms(item):
                    inverted[token].append({"document_id": document_id, "result_id": item.result_id})
        self._inverted_index = {token: postings for token, postings in inverted.items()}

    def _item_terms(self, item: SearchItemInput) -> list[str]:
        return tokenize_text(
            " ".join(
                part
                for part in [
                    item.result_id,
                    item.result_type,
                    item.title or "",
                    item.text or "",
                    item.matched_text or "",
                    item.source_document_id or "",
                    item.entity_type or "",
                    item.relation_type or "",
                    item.status or "",
                    item.source or "",
                    item.date or "",
                ]
                if part
            )
        )
