from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from threading import RLock

from .schemas import OcrDocumentRecord


class OcrDocumentNotFoundError(KeyError):
    pass


@dataclass(frozen=True)
class StoredOcrDocumentPaths:
    root: Path
    metadata: Path


class OcrRepository:
    def __init__(self, cache_dir: Path | str):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._cache: dict[str, OcrDocumentRecord] = {}

    def _paths(self, document_id: str) -> StoredOcrDocumentPaths:
        root = self.cache_dir / document_id
        return StoredOcrDocumentPaths(root=root, metadata=root / "ocr.json")

    def save(self, record: OcrDocumentRecord) -> OcrDocumentRecord:
        paths = self._paths(record.document_id)
        with self._lock:
            paths.root.mkdir(parents=True, exist_ok=True)
            paths.metadata.write_text(record.model_dump_json(indent=2), encoding="utf-8")
            self._cache[record.document_id] = record
        return record

    def get(self, document_id: str) -> OcrDocumentRecord:
        with self._lock:
            if document_id in self._cache:
                return self._cache[document_id]

        paths = self._paths(document_id)
        if not paths.metadata.exists():
            raise OcrDocumentNotFoundError(document_id)

        record = OcrDocumentRecord.model_validate_json(paths.metadata.read_text(encoding="utf-8"))
        with self._lock:
            self._cache[document_id] = record
        return record

    def list(self) -> list[OcrDocumentRecord]:
        records: list[OcrDocumentRecord] = []
        if not self.cache_dir.exists():
            return records
        for metadata_path in sorted(self.cache_dir.glob("*/ocr.json")):
            record = OcrDocumentRecord.model_validate_json(metadata_path.read_text(encoding="utf-8"))
            records.append(record)
            with self._lock:
                self._cache[record.document_id] = record
        return sorted(records, key=lambda item: item.recognized_at, reverse=True)

