from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from urllib.parse import quote
from typing import Any

from .adapters import load_structured_file
from .schemas import EntityDocumentRecord, EntityDocumentSummary, EntityItem, EntitySliceRecord


class EntitiesDocumentNotFoundError(KeyError):
    pass


class EntitiesSliceNotFoundError(KeyError):
    pass


@dataclass(frozen=True)
class EntityDictionaryEntry:
    dictionary_id: str
    name: str
    kind: str
    description: str | None
    source_path: str
    canonical_id: str
    canonical_text: str
    entity_type: str
    language: str
    aliases: list[str]
    synonyms: list[str]
    domain_tags: list[str]
    confidence_boost: float = 0.0

    @property
    def all_terms(self) -> list[str]:
        values = [self.canonical_text, *self.aliases, *self.synonyms]
        seen: set[str] = set()
        output: list[str] = []
        for value in values:
            normalized = value.strip().lower()
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            output.append(value)
        return output


@dataclass(frozen=True)
class EntityDictionaryDefinition:
    dictionary_id: str
    name: str
    kind: str
    description: str | None
    source_path: str
    entries: list[EntityDictionaryEntry]


@dataclass(frozen=True)
class StoredEntityPaths:
    root: Path
    record: Path
    summary: Path


class EntitiesRepository:
    def __init__(self, cache_dir: Path | str, config_dir: Path | None = None, built_in_dir: Path | None = None) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.config_dir = Path(config_dir) if config_dir is not None else None
        self.built_in_dir = Path(built_in_dir) if built_in_dir is not None else Path(__file__).resolve().parent / "data"
        self._lock = RLock()
        self._definitions: list[EntityDictionaryDefinition] = []
        self._entries: list[EntityDictionaryEntry] = []
        self._entries_by_id: dict[str, EntityDictionaryEntry] = {}
        self._slice_index_path = self.cache_dir / "slice_index.json"
        self._slice_index: dict[str, str] = self._load_slice_index()
        self._document_cache: dict[str, EntityDocumentRecord] = {}
        self.reload()

    def reload(self) -> None:
        definitions = self._load_definitions(self.built_in_dir)
        if self.config_dir is not None and self.config_dir.exists():
            definitions.extend(self._load_definitions(self.config_dir))

        with self._lock:
            self._definitions = definitions
            self._entries = [entry for definition in definitions for entry in definition.entries]
            self._entries_by_id = {entry.canonical_id: entry for entry in self._entries}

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

    def list_entries(self) -> list[EntityDictionaryEntry]:
        with self._lock:
            return list(self._entries)

    def get_dictionary_entry(self, canonical_id: str) -> EntityDictionaryEntry | None:
        with self._lock:
            return self._entries_by_id.get(canonical_id)

    def count(self) -> dict[str, int]:
        summaries = self.list_summaries()
        return {
            "documents": len(summaries),
            "entities": sum(summary.entity_count for summary in summaries),
            "entity_types": sum(len(summary.entity_types_count) for summary in summaries),
        }

    def list_summaries(self) -> list[EntityDocumentSummary]:
        summaries: list[EntityDocumentSummary] = []
        if not self.cache_dir.exists():
            return summaries
        for summary_path in sorted(self.cache_dir.glob("*/summary.json")):
            try:
                summary = EntityDocumentSummary.model_validate_json(summary_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            summaries.append(summary)
        return sorted(summaries, key=lambda item: item.extracted_at, reverse=True)

    def get_summary(self, document_id: str) -> EntityDocumentSummary:
        paths = self._paths(document_id)
        if not paths.summary.exists():
            raise EntitiesDocumentNotFoundError(document_id)
        return EntityDocumentSummary.model_validate_json(paths.summary.read_text(encoding="utf-8"))

    def save(self, record: EntityDocumentRecord) -> EntityDocumentRecord:
        paths = self._paths(record.document_id)
        with self._lock:
            paths.root.mkdir(parents=True, exist_ok=True)
            paths.record.write_text(record.model_dump_json(), encoding="utf-8")
            summary = EntityDocumentSummary(
                document_id=record.document_id,
                artifact_id=record.artifact_id,
                source_path=record.source_path,
                filename=record.filename,
                page_count=record.page_count,
                slice_count=record.slice_count,
                entity_count=record.entity_count,
                entity_types_count=record.entity_types_count,
                extracted_at=record.extracted_at,
            )
            paths.summary.write_text(summary.model_dump_json(), encoding="utf-8")
            self._document_cache[record.document_id] = record
            for item in record.items:
                self._slice_index[item.slice_id] = record.document_id
            self._save_slice_index()
        return record

    def get_document(self, document_id: str) -> EntityDocumentRecord:
        with self._lock:
            if document_id in self._document_cache:
                return self._document_cache[document_id]

        paths = self._paths(document_id)
        if not paths.record.exists():
            raise EntitiesDocumentNotFoundError(document_id)
        record = EntityDocumentRecord.model_validate_json(paths.record.read_text(encoding="utf-8"))
        with self._lock:
            self._document_cache[record.document_id] = record
        return record

    def get_slice(self, slice_id: str) -> EntitySliceRecord:
        with self._lock:
            document_id = self._slice_index.get(slice_id)
        if document_id:
            try:
                return self._find_slice_in_record(self.get_document(document_id), slice_id)
            except (EntitiesDocumentNotFoundError, EntitiesSliceNotFoundError):
                pass

        self._rebuild_slice_index()
        with self._lock:
            document_id = self._slice_index.get(slice_id)
        if document_id:
            return self._find_slice_in_record(self.get_document(document_id), slice_id)
        raise EntitiesSliceNotFoundError(slice_id)

    def _find_slice_in_record(self, record: EntityDocumentRecord, slice_id: str) -> EntitySliceRecord:
        items = [item for item in record.items if item.slice_id == slice_id]
        if not items:
            raise EntitiesSliceNotFoundError(slice_id)
        page = items[0].page
        return EntitySliceRecord(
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

    def _paths(self, document_id: str) -> StoredEntityPaths:
        root = self.cache_dir / self._safe_component(document_id)
        return StoredEntityPaths(root=root, record=root / "entities.json", summary=root / "summary.json")

    def _load_definitions(self, root: Path) -> list[EntityDictionaryDefinition]:
        if not root.exists():
            return []
        definitions: list[EntityDictionaryDefinition] = []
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

    def _parse_definition(self, raw: dict[str, Any], path: Path) -> EntityDictionaryDefinition:
        dictionary_id = str(raw.get("dictionary_id") or path.stem)
        name = str(raw.get("name") or dictionary_id)
        kind = str(raw.get("kind") or "entity")
        description = raw.get("description")
        entries = [
            self._parse_entry(dictionary_id, name, kind, description, path, item)
            for item in raw.get("entries", [])
        ]
        return EntityDictionaryDefinition(
            dictionary_id=dictionary_id,
            name=name,
            kind=kind,
            description=description,
            source_path=str(path),
            entries=entries,
        )

    def _parse_entry(
        self,
        dictionary_id: str,
        dictionary_name: str,
        kind: str,
        description: str | None,
        path: Path,
        raw: dict[str, Any],
    ) -> EntityDictionaryEntry:
        canonical_id = str(raw.get("canonical_id"))
        canonical_text = str(raw.get("canonical_text") or raw.get("canonical_term") or canonical_id)
        return EntityDictionaryEntry(
            dictionary_id=dictionary_id,
            name=dictionary_name,
            kind=kind,
            description=description,
            source_path=str(path),
            canonical_id=canonical_id,
            canonical_text=canonical_text,
            entity_type=str(raw.get("entity_type") or kind or "unknown"),
            language=str(raw.get("language") or "auto").lower(),
            aliases=[str(item) for item in raw.get("aliases", [])],
            synonyms=[str(item) for item in raw.get("synonyms", [])],
            domain_tags=[str(item) for item in raw.get("domain_tags", [])],
            confidence_boost=float(raw.get("confidence_boost") or 0.0),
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
            except EntitiesDocumentNotFoundError:
                continue
            for item in record.items:
                rebuilt[item.slice_id] = record.document_id
        with self._lock:
            self._slice_index = rebuilt
            self._save_slice_index()

