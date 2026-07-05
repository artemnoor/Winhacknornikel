from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from urllib.parse import quote
from typing import Any

from .adapters import load_structured_file
from .schemas import RelationDocumentRecord, RelationDocumentSummary, RelationItem, RelationSliceRecord


class RelationsDocumentNotFoundError(KeyError):
    pass


class RelationsSliceNotFoundError(KeyError):
    pass


@dataclass(frozen=True)
class RelationDictionaryEntry:
    relation_type: str
    source_types: list[str]
    target_types: list[str]
    trigger_keywords: list[str]
    extraction_method: str
    confidence_base: float
    description: str | None = None


@dataclass(frozen=True)
class RelationDictionaryDefinition:
    dictionary_id: str
    name: str
    kind: str
    description: str | None
    source_path: str
    entries: list[RelationDictionaryEntry]


@dataclass(frozen=True)
class StoredRelationPaths:
    root: Path
    record: Path
    summary: Path


class RelationsRepository:
    def __init__(self, cache_dir: Path | str, config_dir: Path | None = None, built_in_dir: Path | None = None) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.config_dir = Path(config_dir) if config_dir is not None else None
        self.built_in_dir = Path(built_in_dir) if built_in_dir is not None else Path(__file__).resolve().parent / "data"
        self._lock = RLock()
        self._definitions: list[RelationDictionaryDefinition] = []
        self._slice_index_path = self.cache_dir / "slice_index.json"
        self._slice_index: dict[str, str] = self._load_slice_index()
        self._document_cache: dict[str, RelationDocumentRecord] = {}
        self.reload()

    def reload(self) -> None:
        definitions = self._load_definitions(self.built_in_dir)
        if self.config_dir is not None and self.config_dir.exists():
            definitions.extend(self._load_definitions(self.config_dir))
        with self._lock:
            self._definitions = definitions

    def list_rules(self) -> list[RelationDictionaryEntry]:
        with self._lock:
            return [entry for definition in self._definitions for entry in definition.entries]

    def list_dictionaries(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {
                    "dictionary_id": definition.dictionary_id,
                    "name": definition.name,
                    "kind": definition.kind,
                    "description": definition.description,
                    "entry_count": len(definition.entries),
                    "source_path": definition.source_path,
                }
                for definition in self._definitions
            ]

    def count(self) -> dict[str, int]:
        summaries = self.list_summaries()
        return {
            "documents": len(summaries),
            "relations": sum(summary.relation_count for summary in summaries),
        }

    def list_summaries(self) -> list[RelationDocumentSummary]:
        summaries: list[RelationDocumentSummary] = []
        if not self.cache_dir.exists():
            return summaries
        for summary_path in sorted(self.cache_dir.glob("*/summary.json")):
            try:
                summary = RelationDocumentSummary.model_validate_json(summary_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            summaries.append(summary)
        return sorted(summaries, key=lambda item: item.extracted_at, reverse=True)

    def get_summary(self, document_id: str) -> RelationDocumentSummary:
        paths = self._paths(document_id)
        if not paths.summary.exists():
            raise RelationsDocumentNotFoundError(document_id)
        return RelationDocumentSummary.model_validate_json(paths.summary.read_text(encoding="utf-8"))

    def save(self, record: RelationDocumentRecord) -> RelationDocumentRecord:
        paths = self._paths(record.document_id)
        with self._lock:
            paths.root.mkdir(parents=True, exist_ok=True)
            paths.record.write_text(record.model_dump_json(), encoding="utf-8")
            summary = RelationDocumentSummary(
                document_id=record.document_id,
                artifact_id=record.artifact_id,
                source_path=record.source_path,
                filename=record.filename,
                slice_count=record.slice_count,
                entity_count=record.entity_count,
                relation_count=record.relation_count,
                relation_types_count=record.relation_types_count,
                extracted_at=record.extracted_at,
            )
            paths.summary.write_text(summary.model_dump_json(), encoding="utf-8")
            self._document_cache[record.document_id] = record
            for item in record.items:
                self._slice_index[item.slice_id] = record.document_id
            self._save_slice_index()
        return record

    def get_document(self, document_id: str) -> RelationDocumentRecord:
        with self._lock:
            if document_id in self._document_cache:
                return self._document_cache[document_id]
        paths = self._paths(document_id)
        if not paths.record.exists():
            raise RelationsDocumentNotFoundError(document_id)
        record = RelationDocumentRecord.model_validate_json(paths.record.read_text(encoding="utf-8"))
        with self._lock:
            self._document_cache[record.document_id] = record
        return record

    def get_slice(self, slice_id: str) -> RelationSliceRecord:
        with self._lock:
            document_id = self._slice_index.get(slice_id)
        if document_id:
            try:
                return self._find_slice_in_record(self.get_document(document_id), slice_id)
            except (RelationsDocumentNotFoundError, RelationsSliceNotFoundError):
                pass
        self._rebuild_slice_index()
        with self._lock:
            document_id = self._slice_index.get(slice_id)
        if document_id:
            return self._find_slice_in_record(self.get_document(document_id), slice_id)
        raise RelationsSliceNotFoundError(slice_id)

    def _find_slice_in_record(self, record: RelationDocumentRecord, slice_id: str) -> RelationSliceRecord:
        items = [item for item in record.items if item.slice_id == slice_id]
        if not items:
            raise RelationsSliceNotFoundError(slice_id)
        page = items[0].page
        return RelationSliceRecord(
            document_id=record.document_id,
            slice_id=slice_id,
            page=page,
            count=len(items),
            items=items,
            extracted_at=record.extracted_at,
        )

    def _safe_component(self, value: str) -> str:
        normalized = str(value).strip()
        if not normalized:
            raise ValueError("document_id must not be empty")
        return quote(normalized, safe="-_.:@")

    def _paths(self, document_id: str) -> StoredRelationPaths:
        root = self.cache_dir / self._safe_component(document_id)
        return StoredRelationPaths(root=root, record=root / "relations.json", summary=root / "summary.json")

    def _load_definitions(self, root: Path) -> list[RelationDictionaryDefinition]:
        if not root.exists():
            return []
        definitions: list[RelationDictionaryDefinition] = []
        for path in sorted(root.glob("*")):
            if path.is_dir():
                continue
            if path.suffix.lower() not in {".json", ".yml", ".yaml"}:
                continue
            raw = load_structured_file(path)
            if not raw:
                continue
            definitions.append(self._parse_definition(raw, path))
        return definitions

    def _parse_definition(self, raw: dict[str, Any], path: Path) -> RelationDictionaryDefinition:
        dictionary_id = str(raw.get("dictionary_id") or path.stem)
        name = str(raw.get("name") or dictionary_id)
        kind = str(raw.get("kind") or "relation")
        description = raw.get("description")
        entries = [self._parse_entry(path, item) for item in raw.get("entries", [])]
        return RelationDictionaryDefinition(
            dictionary_id=dictionary_id,
            name=name,
            kind=kind,
            description=description,
            source_path=str(path),
            entries=entries,
        )

    def _parse_entry(self, path: Path, raw: dict[str, Any]) -> RelationDictionaryEntry:
        return RelationDictionaryEntry(
            relation_type=str(raw.get("relation_type")),
            source_types=[str(item) for item in raw.get("source_types", [])],
            target_types=[str(item) for item in raw.get("target_types", [])],
            trigger_keywords=[str(item) for item in raw.get("trigger_keywords", [])],
            extraction_method=str(raw.get("extraction_method") or "rule"),
            confidence_base=float(raw.get("confidence_base") or 0.78),
            description=raw.get("description"),
        )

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
                record = self.get_document(summary.document_id)
            except RelationsDocumentNotFoundError:
                continue
            for item in record.items:
                rebuilt[item.slice_id] = record.document_id
        with self._lock:
            self._slice_index = rebuilt
            self._save_slice_index()

