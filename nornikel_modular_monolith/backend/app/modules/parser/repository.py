from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Any, Iterable

from .schemas import ParsedDocumentRecord, ParserBlock, ParserImage, ParserPage, ParserTable


class ParsedDocumentNotFoundError(KeyError):
    pass


@dataclass(frozen=True)
class StoredParsedDocumentPaths:
    root: Path
    summary: Path
    legacy_summary: Path
    pages: Path
    blocks: Path
    tables: Path
    images: Path


class ParserRepository:
    def __init__(self, cache_dir: Path | str):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._cache: dict[str, ParsedDocumentRecord] = {}

    def _paths(self, document_id: str) -> StoredParsedDocumentPaths:
        root = self.cache_dir / document_id
        return StoredParsedDocumentPaths(
            root=root,
            summary=root / "summary.json",
            legacy_summary=root / "parsed.json",
            pages=root / "pages.jsonl",
            blocks=root / "blocks.jsonl",
            tables=root / "tables.jsonl",
            images=root / "images.jsonl",
        )

    def describe_paths(self, document_id: str) -> dict[str, str]:
        paths = self._paths(document_id)
        return {
            "root": str(paths.root),
            "summary": str(paths.summary),
            "parsed": str(paths.legacy_summary),
            "pages": str(paths.pages),
            "blocks": str(paths.blocks),
            "tables": str(paths.tables),
            "images": str(paths.images),
        }

    def save(
        self,
        record: ParsedDocumentRecord,
        *,
        pages: list[ParserPage],
        blocks: list[ParserBlock],
        tables: list[ParserTable],
        images: list[ParserImage],
    ) -> ParsedDocumentRecord:
        paths = self._paths(record.document_id)
        cache_paths = self.describe_paths(record.document_id)
        result_ids = {
            "summary": record.document_id,
            "pages": f"{record.document_id}:pages",
            "blocks": f"{record.document_id}:blocks",
            "tables": f"{record.document_id}:tables",
            "images": f"{record.document_id}:images",
        }
        persisted_record = record.model_copy(update={"cache_paths": cache_paths, "result_ids": result_ids})

        with self._lock:
            paths.root.mkdir(parents=True, exist_ok=True)
            summary_json = persisted_record.model_dump_json(indent=2)
            paths.summary.write_text(summary_json, encoding="utf-8")
            paths.legacy_summary.write_text(summary_json, encoding="utf-8")
            self._write_jsonl(paths.pages, pages)
            self._write_jsonl(paths.blocks, blocks)
            self._write_jsonl(paths.tables, tables)
            self._write_jsonl(paths.images, images)
            self._cache[record.document_id] = persisted_record
        return persisted_record

    def save_summary(self, record: ParsedDocumentRecord) -> ParsedDocumentRecord:
        paths = self._paths(record.document_id)
        summary_json = record.model_dump_json(indent=2)
        with self._lock:
            paths.root.mkdir(parents=True, exist_ok=True)
            paths.summary.write_text(summary_json, encoding="utf-8")
            paths.legacy_summary.write_text(summary_json, encoding="utf-8")
            self._cache[record.document_id] = record
        return record

    def get(self, document_id: str) -> ParsedDocumentRecord:
        with self._lock:
            if document_id in self._cache:
                return self._cache[document_id]

        paths = self._paths(document_id)
        record = self._load_record(paths)
        if record is None:
            raise ParsedDocumentNotFoundError(document_id)

        with self._lock:
            self._cache[document_id] = record
        return record

    def list(self) -> list[ParsedDocumentRecord]:
        records: list[ParsedDocumentRecord] = []
        for summary_path in self._iter_summary_files():
            record = self._load_record_from_path(summary_path)
            if record is None:
                continue
            records.append(record)
            with self._lock:
                self._cache[record.document_id] = record
        return sorted(records, key=lambda item: item.parsed_at, reverse=True)

    def exists(self, document_id: str) -> bool:
        try:
            self.get(document_id)
        except ParsedDocumentNotFoundError:
            return False
        return True

    def load_collection(
        self,
        document_id: str,
        collection: str,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        paths = self._paths(document_id)
        collection_path = self._collection_path(paths, collection)
        if collection_path.exists():
            return self._read_jsonl(collection_path, limit=limit, offset=offset)

        legacy_record = self._load_record(paths)
        if legacy_record is None:
            raise ParsedDocumentNotFoundError(document_id)

        items = getattr(legacy_record, collection, [])
        payload = [item.model_dump(mode="json") if hasattr(item, "model_dump") else item for item in items]
        total = len(payload)
        if offset < 0:
            offset = 0
        if limit is None:
            return payload[offset:], total
        return payload[offset : offset + limit], total

    def _collection_path(self, paths: StoredParsedDocumentPaths, collection: str) -> Path:
        mapping = {
            "pages": paths.pages,
            "blocks": paths.blocks,
            "tables": paths.tables,
            "images": paths.images,
        }
        return mapping[collection]

    def _load_record(self, paths: StoredParsedDocumentPaths) -> ParsedDocumentRecord | None:
        for path in (paths.summary, paths.legacy_summary):
            if path.exists():
                return self._load_record_from_path(path)
        return None

    def _load_record_from_path(self, path: Path) -> ParsedDocumentRecord | None:
        if not path.exists():
            return None
        return ParsedDocumentRecord.model_validate_json(path.read_text(encoding="utf-8"))

    def _read_jsonl(self, path: Path, *, limit: int | None, offset: int) -> tuple[list[dict[str, Any]], int]:
        items: list[dict[str, Any]] = []
        total = 0
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                if total >= offset and (limit is None or len(items) < limit):
                    items.append(json.loads(line))
                total += 1
        return items, total

    def _write_jsonl(self, path: Path, items: Iterable[Any]) -> None:
        with path.open("w", encoding="utf-8") as handle:
            for item in items:
                if hasattr(item, "model_dump_json"):
                    handle.write(item.model_dump_json())
                else:
                    handle.write(json.dumps(item, ensure_ascii=False))
                handle.write("\n")

    def _iter_summary_files(self) -> Iterable[Path]:
        if not self.cache_dir.exists():
            return []

        summary_files: list[Path] = []
        for root in sorted(self.cache_dir.iterdir()):
            if not root.is_dir():
                continue
            summary_path = root / "summary.json"
            legacy_path = root / "parsed.json"
            if summary_path.exists():
                summary_files.append(summary_path)
            elif legacy_path.exists():
                summary_files.append(legacy_path)
        return summary_files
