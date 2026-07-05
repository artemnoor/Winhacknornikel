from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from threading import RLock
from typing import Iterable

from .schemas import StorageArtifactRecord


class StorageArtifactNotFoundError(KeyError):
    pass


@dataclass(frozen=True)
class StoredArtifactPaths:
    root: Path
    metadata: Path
    content: Path


class StorageRepository:
    def __init__(self, storage_dir: Path | str):
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._cache: dict[str, StorageArtifactRecord] = {}

    def _paths(self, artifact_id: str) -> StoredArtifactPaths:
        root = self.storage_dir / artifact_id
        return StoredArtifactPaths(
            root=root,
            metadata=root / "metadata.json",
            content=root / "content.bin",
        )

    def save(
        self,
        record: StorageArtifactRecord,
        content: bytes,
        *,
        persist_content: bool = True,
        persist_metadata: bool = True,
    ) -> StorageArtifactRecord:
        paths = self._paths(record.artifact_id)
        with self._lock:
            paths.root.mkdir(parents=True, exist_ok=True)
            if persist_content:
                paths.content.write_bytes(content)
            if persist_metadata:
                paths.metadata.write_text(record.model_dump_json(indent=2), encoding="utf-8")
            self._cache[record.artifact_id] = record
        return record

    def get(self, artifact_id: str) -> StorageArtifactRecord:
        with self._lock:
            if artifact_id in self._cache:
                return self._cache[artifact_id]

        paths = self._paths(artifact_id)
        if not paths.metadata.exists():
            raise StorageArtifactNotFoundError(artifact_id)

        record = StorageArtifactRecord.model_validate_json(paths.metadata.read_text(encoding="utf-8"))
        with self._lock:
            self._cache[artifact_id] = record
        return record

    def list(self, document_id: str | None = None) -> list[StorageArtifactRecord]:
        records: list[StorageArtifactRecord] = []
        for metadata_path in self._iter_metadata_files():
            record = StorageArtifactRecord.model_validate_json(metadata_path.read_text(encoding="utf-8"))
            if document_id is not None and record.document_id != document_id:
                continue
            records.append(record)
            with self._lock:
                self._cache[record.artifact_id] = record
        return sorted(records, key=lambda item: item.created_at, reverse=True)

    def load_content(self, artifact_id: str) -> bytes | None:
        paths = self._paths(artifact_id)
        if not paths.content.exists():
            return None
        return paths.content.read_bytes()

    def checksum(self, content: bytes) -> str:
        return sha256(content).hexdigest()

    def _iter_metadata_files(self) -> Iterable[Path]:
        if not self.storage_dir.exists():
            return []
        return sorted(self.storage_dir.glob("*/metadata.json"))

