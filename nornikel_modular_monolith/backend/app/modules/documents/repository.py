from __future__ import annotations

import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from threading import RLock
from typing import Iterable

from .schemas import DocumentRecord


class DocumentNotFoundError(KeyError):
    pass


@dataclass(frozen=True)
class StoredDocumentPaths:
    root: Path
    metadata: Path
    content: Path


class DocumentRepository:
    def __init__(self, storage_dir: Path | str):
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._cache: dict[str, DocumentRecord] = {}

    def _paths(self, document_id: str) -> StoredDocumentPaths:
        root = self.storage_dir / document_id
        return StoredDocumentPaths(
            root=root,
            metadata=root / "metadata.json",
            content=root / "content.bin",
        )

    def save(
        self,
        record: DocumentRecord,
        content: bytes,
        *,
        persist_content: bool = True,
        persist_metadata: bool = True,
    ) -> DocumentRecord:
        paths = self._paths(record.document_id)
        with self._lock:
            paths.root.mkdir(parents=True, exist_ok=True)
            if persist_content:
                paths.content.write_bytes(content)
            if persist_metadata:
                paths.metadata.write_text(record.model_dump_json(indent=2), encoding="utf-8")
            self._cache[record.document_id] = record
        return record

    def get(self, document_id: str) -> DocumentRecord:
        with self._lock:
            if document_id in self._cache:
                return self._cache[document_id]

        paths = self._paths(document_id)
        if not paths.metadata.exists():
            raise DocumentNotFoundError(document_id)

        record = DocumentRecord.model_validate_json(paths.metadata.read_text(encoding="utf-8"))
        with self._lock:
            self._cache[document_id] = record
        return record

    def exists(self, document_id: str) -> bool:
        try:
            self.get(document_id)
        except DocumentNotFoundError:
            return False
        return True

    def list(self) -> list[DocumentRecord]:
        records: list[DocumentRecord] = []
        for metadata_path in self._iter_metadata_files():
            record = DocumentRecord.model_validate_json(metadata_path.read_text(encoding="utf-8"))
            records.append(record)
            with self._lock:
                self._cache[record.document_id] = record
        return sorted(records, key=lambda item: item.created_at, reverse=True)

    def load_content(self, document_id: str) -> bytes | None:
        paths = self._paths(document_id)
        if not paths.content.exists():
            return None
        return paths.content.read_bytes()

    def checksum(self, content: bytes) -> str:
        return sha256(content).hexdigest()

    def _iter_metadata_files(self) -> Iterable[Path]:
        if not self.storage_dir.exists():
            return []
        return sorted(self.storage_dir.glob("*/metadata.json"))
