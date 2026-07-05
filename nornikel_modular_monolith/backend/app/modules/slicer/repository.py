from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from urllib.parse import quote

from .schemas import SlicedDocumentRecord, SlicerSlice


class SlicedDocumentNotFoundError(KeyError):
    pass


class SlicerSliceNotFoundError(KeyError):
    pass


@dataclass(frozen=True)
class StoredSlicerPaths:
    root: Path
    metadata: Path


class SlicerRepository:
    def __init__(self, cache_dir: Path | str):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._cache: dict[str, SlicedDocumentRecord] = {}
        self._slice_index_path = self.cache_dir / "slice_index.json"
        self._slice_index: dict[str, str] = self._load_slice_index()

    def _safe_component(self, value: str) -> str:
        normalized = str(value).strip()
        if not normalized:
            raise ValueError("document_id must not be empty")
        return quote(normalized, safe="-_.:@")

    def _paths(self, document_id: str) -> StoredSlicerPaths:
        root = self.cache_dir / self._safe_component(document_id)
        return StoredSlicerPaths(root=root, metadata=root / "slicer.json")

    def save(self, record: SlicedDocumentRecord) -> SlicedDocumentRecord:
        paths = self._paths(record.document_id)
        with self._lock:
            paths.root.mkdir(parents=True, exist_ok=True)
            paths.metadata.write_text(record.model_dump_json(), encoding="utf-8")
            self._cache[record.document_id] = record
            for slice_item in record.slices:
                self._slice_index[slice_item.slice_id] = record.document_id
            self._save_slice_index()
        return record

    def get(self, document_id: str) -> SlicedDocumentRecord:
        with self._lock:
            if document_id in self._cache:
                return self._cache[document_id]

        paths = self._paths(document_id)
        if not paths.metadata.exists():
            raise SlicedDocumentNotFoundError(document_id)

        record = SlicedDocumentRecord.model_validate_json(paths.metadata.read_text(encoding="utf-8"))
        with self._lock:
            self._cache[record.document_id] = record
        return record

    def list(self) -> list[SlicedDocumentRecord]:
        records: list[SlicedDocumentRecord] = []
        if not self.cache_dir.exists():
            return records
        for metadata_path in sorted(self.cache_dir.glob("*/slicer.json")):
            try:
                record = SlicedDocumentRecord.model_validate_json(metadata_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            records.append(record)
            with self._lock:
                self._cache[record.document_id] = record
        return sorted(records, key=lambda item: item.generated_at, reverse=True)

    def get_slice(self, slice_id: str) -> SlicerSlice:
        with self._lock:
            document_id = self._slice_index.get(slice_id)
        if document_id:
            try:
                return self._find_slice_in_record(self.get(document_id), slice_id)
            except (SlicedDocumentNotFoundError, SlicerSliceNotFoundError):
                pass

        self._rebuild_slice_index()
        with self._lock:
            document_id = self._slice_index.get(slice_id)
        if document_id:
            return self._find_slice_in_record(self.get(document_id), slice_id)
        raise SlicerSliceNotFoundError(slice_id)

    def _find_slice_in_record(self, record: SlicedDocumentRecord, slice_id: str) -> SlicerSlice:
        for slice_item in record.slices:
            if slice_item.slice_id == slice_id:
                return slice_item
        raise SlicerSliceNotFoundError(slice_id)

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
        for record in self.list():
            for slice_item in record.slices:
                rebuilt[slice_item.slice_id] = record.document_id
        with self._lock:
            self._slice_index = rebuilt
            self._save_slice_index()
