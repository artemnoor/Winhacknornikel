from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from urllib.parse import quote
from typing import Any

from .schemas import ConfidenceDocumentRecord, ConfidenceSliceRecord


class ConfidenceDocumentNotFoundError(KeyError):
    pass


class ConfidenceSliceNotFoundError(KeyError):
    pass


@dataclass(frozen=True)
class StoredConfidencePaths:
    root: Path
    record: Path
    summary: Path


class ConfidenceRepository:
    def __init__(self, cache_dir: Path | str) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._document_cache: dict[str, ConfidenceDocumentRecord] = {}
        self._slice_index_path = self.cache_dir / "slice_index.json"
        self._slice_index: dict[str, str] = self._load_slice_index()

    def save(self, record: ConfidenceDocumentRecord) -> ConfidenceDocumentRecord:
        paths = self._paths(record.document_id)
        with self._lock:
            paths.root.mkdir(parents=True, exist_ok=True)
            paths.record.write_text(record.model_dump_json(), encoding="utf-8")
            paths.summary.write_text(
                json.dumps(
                    {
                        "document_id": record.document_id,
                        "artifact_id": record.artifact_id,
                        "source_path": record.source_path,
                        "filename": record.filename,
                        "entity_count": record.entity_count,
                        "relation_count": record.relation_count,
                        "item_count": record.item_count,
                        "slice_count": record.slice_count,
                        "average_confidence": record.average_confidence,
                        "confidence_levels": record.confidence_levels,
                        "evaluated_at": record.evaluated_at.isoformat(),
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            self._document_cache[record.document_id] = record
            for item in record.items:
                if item.slice_id:
                    self._slice_index[item.score_id] = record.document_id
                    self._slice_index[item.slice_id] = record.document_id
            self._save_slice_index()
        return record

    def get_document(self, document_id: str) -> ConfidenceDocumentRecord:
        with self._lock:
            if document_id in self._document_cache:
                return self._document_cache[document_id]
        paths = self._paths(document_id)
        if not paths.record.exists():
            raise ConfidenceDocumentNotFoundError(document_id)
        record = ConfidenceDocumentRecord.model_validate_json(paths.record.read_text(encoding="utf-8"))
        with self._lock:
            self._document_cache[record.document_id] = record
        return record

    def get_slice(self, slice_id: str) -> ConfidenceSliceRecord:
        with self._lock:
            document_id = self._slice_index.get(slice_id)
        if document_id:
            try:
                return self._find_slice_in_document(self.get_document(document_id), slice_id)
            except (ConfidenceDocumentNotFoundError, ConfidenceSliceNotFoundError):
                pass
        self._rebuild_slice_index()
        with self._lock:
            document_id = self._slice_index.get(slice_id)
        if document_id:
            return self._find_slice_in_document(self.get_document(document_id), slice_id)
        raise ConfidenceSliceNotFoundError(slice_id)

    def list_summaries(self) -> list[dict[str, Any]]:
        if not self.cache_dir.exists():
            return []
        summaries: list[dict[str, Any]] = []
        for path in sorted(self.cache_dir.glob("*/summary.json")):
            try:
                summaries.append(json.loads(path.read_text(encoding="utf-8")))
            except Exception:
                continue
        return summaries

    def count(self) -> dict[str, int]:
        summaries = self.list_summaries()
        return {
            "documents": len(summaries),
            "items": sum(int(summary.get("item_count") or 0) for summary in summaries),
            "entities": sum(int(summary.get("entity_count") or 0) for summary in summaries),
            "relations": sum(int(summary.get("relation_count") or 0) for summary in summaries),
        }

    def _find_slice_in_document(self, record: ConfidenceDocumentRecord, slice_id: str) -> ConfidenceSliceRecord:
        items = [item for item in record.items if item.slice_id == slice_id]
        if not items:
            raise ConfidenceSliceNotFoundError(slice_id)
        page = items[0].page or 1
        return ConfidenceSliceRecord(
            document_id=record.document_id,
            slice_id=slice_id,
            page=page,
            count=len(items),
            average_confidence=sum(item.confidence for item in items) / len(items),
            items=items,
            evaluated_at=record.evaluated_at,
        )

    def _safe_component(self, value: str) -> str:
        normalized = str(value).strip()
        if not normalized:
            raise ValueError("document_id must not be empty")
        return quote(normalized, safe="-_.:@")

    def _paths(self, document_id: str) -> StoredConfidencePaths:
        root = self.cache_dir / self._safe_component(document_id)
        return StoredConfidencePaths(root=root, record=root / "confidence.json", summary=root / "summary.json")

    def _load_slice_index(self) -> dict[str, str]:
        if not self._slice_index_path.exists():
            return {}
        try:
            raw = json.loads(self._slice_index_path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        if not isinstance(raw, dict):
            return {}
        return {str(slice_id): str(document_id) for slice_id, document_id in raw.items() if slice_id and document_id}

    def _save_slice_index(self) -> None:
        self._slice_index_path.write_text(
            json.dumps(self._slice_index, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )

    def _rebuild_slice_index(self) -> None:
        rebuilt: dict[str, str] = {}
        for summary in self.list_summaries():
            try:
                record = self.get_document(summary["document_id"])
            except ConfidenceDocumentNotFoundError:
                continue
            for item in record.items:
                if item.slice_id:
                    rebuilt[item.slice_id] = record.document_id
        with self._lock:
            self._slice_index = rebuilt
            self._save_slice_index()

