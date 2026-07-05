from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Any
from urllib.parse import quote

from .schemas import ContradictionDocumentRecord, ContradictionItem, ContradictionSliceRecord


class ContradictionDocumentNotFoundError(KeyError):
    pass


class ContradictionNotFoundError(KeyError):
    pass


class ContradictionSliceNotFoundError(KeyError):
    pass


@dataclass(frozen=True)
class StoredContradictionPaths:
    root: Path
    record: Path
    summary: Path


class ContradictionsRepository:
    def __init__(self, cache_dir: Path | str) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._document_cache: dict[str, ContradictionDocumentRecord] = {}
        self._contradiction_index_path = self.cache_dir / "contradiction_index.json"
        self._slice_index_path = self.cache_dir / "slice_index.json"
        self._contradiction_index: dict[str, str] = self._load_index(self._contradiction_index_path)
        self._slice_index: dict[str, str] = self._load_index(self._slice_index_path)

    def save(self, record: ContradictionDocumentRecord) -> ContradictionDocumentRecord:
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
                        "contradiction_count": record.contradiction_count,
                        "contradiction_type_counts": record.contradiction_type_counts,
                        "severity_counts": record.severity_counts,
                        "status_counts": record.status_counts,
                        "required_review": record.required_review,
                        "detected_at": record.detected_at.isoformat(),
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            self._document_cache[record.document_id] = record
            for item in record.items:
                self._contradiction_index[item.contradiction_id] = record.document_id
                if item.slice_id:
                    self._slice_index[item.slice_id] = record.document_id
            self._save_index(self._contradiction_index_path, self._contradiction_index)
            self._save_index(self._slice_index_path, self._slice_index)
        return record

    def get_document(self, document_id: str) -> ContradictionDocumentRecord:
        with self._lock:
            if document_id in self._document_cache:
                return self._document_cache[document_id]
        paths = self._paths(document_id)
        if not paths.record.exists():
            raise ContradictionDocumentNotFoundError(document_id)
        record = ContradictionDocumentRecord.model_validate_json(paths.record.read_text(encoding="utf-8"))
        with self._lock:
            self._document_cache[record.document_id] = record
        return record

    def get_contradiction(self, contradiction_id: str) -> ContradictionItem:
        with self._lock:
            document_id = self._contradiction_index.get(contradiction_id)
        if document_id:
            try:
                return self._find_contradiction_in_document(self.get_document(document_id), contradiction_id)
            except (ContradictionDocumentNotFoundError, ContradictionNotFoundError):
                pass
        self._rebuild_indices()
        with self._lock:
            document_id = self._contradiction_index.get(contradiction_id)
        if document_id:
            return self._find_contradiction_in_document(self.get_document(document_id), contradiction_id)
        raise ContradictionNotFoundError(contradiction_id)

    def get_slice(self, slice_id: str) -> ContradictionSliceRecord:
        with self._lock:
            document_id = self._slice_index.get(slice_id)
        if document_id:
            try:
                return self._find_slice_in_document(self.get_document(document_id), slice_id)
            except (ContradictionDocumentNotFoundError, ContradictionSliceNotFoundError):
                pass
        self._rebuild_indices()
        with self._lock:
            document_id = self._slice_index.get(slice_id)
        if document_id:
            return self._find_slice_in_document(self.get_document(document_id), slice_id)
        raise ContradictionSliceNotFoundError(slice_id)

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
            "contradictions": sum(int(summary.get("contradiction_count") or 0) for summary in summaries),
        }

    def _find_contradiction_in_document(self, record: ContradictionDocumentRecord, contradiction_id: str) -> ContradictionItem:
        for item in record.items:
            if item.contradiction_id == contradiction_id:
                return item
        raise ContradictionNotFoundError(contradiction_id)

    def _find_slice_in_document(self, record: ContradictionDocumentRecord, slice_id: str) -> ContradictionSliceRecord:
        items = [item for item in record.items if item.slice_id == slice_id]
        if not items:
            raise ContradictionSliceNotFoundError(slice_id)
        page = items[0].page or 1
        return ContradictionSliceRecord(
            document_id=record.document_id,
            slice_id=slice_id,
            page=page,
            count=len(items),
            items=items,
            title=record.filename,
            detected_at=record.detected_at,
        )

    def _safe_component(self, value: str) -> str:
        normalized = str(value).strip()
        if not normalized:
            raise ValueError("document_id must not be empty")
        return quote(normalized, safe="-_.:@")

    def _paths(self, document_id: str) -> StoredContradictionPaths:
        root = self.cache_dir / self._safe_component(document_id)
        return StoredContradictionPaths(root=root, record=root / "contradictions.json", summary=root / "summary.json")

    def _load_index(self, path: Path) -> dict[str, str]:
        if not path.exists():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        if not isinstance(raw, dict):
            return {}
        return {str(key): str(value) for key, value in raw.items() if key and value}

    def _save_index(self, path: Path, data: dict[str, str]) -> None:
        path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    def _rebuild_indices(self) -> None:
        rebuilt_contradictions: dict[str, str] = {}
        rebuilt_slices: dict[str, str] = {}
        for summary in self.list_summaries():
            try:
                record = self.get_document(summary["document_id"])
            except ContradictionDocumentNotFoundError:
                continue
            for item in record.items:
                rebuilt_contradictions[item.contradiction_id] = record.document_id
                if item.slice_id:
                    rebuilt_slices[item.slice_id] = record.document_id
        with self._lock:
            self._contradiction_index = rebuilt_contradictions
            self._slice_index = rebuilt_slices
            self._save_index(self._contradiction_index_path, self._contradiction_index)
            self._save_index(self._slice_index_path, self._slice_index)
