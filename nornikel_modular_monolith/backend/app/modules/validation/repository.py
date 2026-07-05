from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Any
from urllib.parse import quote

from .schemas import ValidationDocumentRecord, ValidationSliceRecord


class ValidationDocumentNotFoundError(KeyError):
    pass


class ValidationSliceNotFoundError(KeyError):
    pass


@dataclass(frozen=True)
class StoredValidationPaths:
    root: Path
    record: Path
    summary: Path


class ValidationRepository:
    def __init__(self, cache_dir: Path | str) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._document_cache: dict[str, ValidationDocumentRecord] = {}
        self._slice_index_path = self.cache_dir / "slice_index.json"
        self._slice_index: dict[str, str] = self._load_slice_index()

    def save(self, record: ValidationDocumentRecord) -> ValidationDocumentRecord:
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
                        "item_count": record.item_count,
                        "entity_count": record.entity_count,
                        "relation_count": record.relation_count,
                        "confidence_count": record.confidence_count,
                        "validation_status": record.validation_status.value,
                        "validation_status_counts": record.validation_status_counts,
                        "validation_reason": record.validation_reason,
                        "required_review": record.required_review,
                        "suggested_next_action": record.suggested_next_action,
                        "validated_at": record.validated_at.isoformat(),
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            self._document_cache[record.document_id] = record
            for item in record.items:
                if item.slice_id:
                    self._slice_index[item.validation_id] = record.document_id
                    self._slice_index[item.slice_id] = record.document_id
            self._save_slice_index()
        return record

    def get_document(self, document_id: str) -> ValidationDocumentRecord:
        with self._lock:
            if document_id in self._document_cache:
                return self._document_cache[document_id]
        paths = self._paths(document_id)
        if not paths.record.exists():
            raise ValidationDocumentNotFoundError(document_id)
        record = ValidationDocumentRecord.model_validate_json(paths.record.read_text(encoding="utf-8"))
        with self._lock:
            self._document_cache[record.document_id] = record
        return record

    def get_slice(self, slice_id: str) -> ValidationSliceRecord:
        with self._lock:
            document_id = self._slice_index.get(slice_id)
        if document_id:
            try:
                return self._find_slice_in_document(self.get_document(document_id), slice_id)
            except (ValidationDocumentNotFoundError, ValidationSliceNotFoundError):
                pass
        self._rebuild_slice_index()
        with self._lock:
            document_id = self._slice_index.get(slice_id)
        if document_id:
            return self._find_slice_in_document(self.get_document(document_id), slice_id)
        raise ValidationSliceNotFoundError(slice_id)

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

    def _find_slice_in_document(self, record: ValidationDocumentRecord, slice_id: str) -> ValidationSliceRecord:
        items = [item for item in record.items if item.slice_id == slice_id]
        if not items:
            raise ValidationSliceNotFoundError(slice_id)
        page = items[0].page or 1
        return ValidationSliceRecord(
            document_id=record.document_id,
            slice_id=slice_id,
            page=page,
            count=len(items),
            items=items,
            title=record.filename,
            validated_at=record.validated_at,
        )

    def _safe_component(self, value: str) -> str:
        normalized = str(value).strip()
        if not normalized:
            raise ValueError("document_id must not be empty")
        return quote(normalized, safe="-_.:@")

    def _paths(self, document_id: str) -> StoredValidationPaths:
        root = self.cache_dir / self._safe_component(document_id)
        return StoredValidationPaths(root=root, record=root / "validation.json", summary=root / "summary.json")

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
            except ValidationDocumentNotFoundError:
                continue
            for item in record.items:
                if item.slice_id:
                    rebuilt[item.slice_id] = record.document_id
        with self._lock:
            self._slice_index = rebuilt
            self._save_slice_index()
