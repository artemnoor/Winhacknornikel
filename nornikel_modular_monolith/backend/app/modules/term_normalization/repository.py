from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Any, Iterable

from .adapters import load_structured_file, normalize_for_match


class TermDictionaryNotFoundError(KeyError):
    pass


@dataclass(frozen=True)
class TermDictionaryEntry:
    dictionary_id: str
    dictionary_name: str
    kind: str
    description: str | None
    source_path: str
    canonical_id: str
    canonical_term: str
    term_type: str
    language: str
    aliases: list[str]
    synonyms: list[str]
    domain_tags: list[str]
    normalized_unit: str | None = None

    @property
    def all_terms(self) -> list[str]:
        values = [self.canonical_term, *self.aliases, *self.synonyms]
        seen: set[str] = set()
        output: list[str] = []
        for value in values:
            normalized = normalize_for_match(value)
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            output.append(value)
        return output


@dataclass(frozen=True)
class TermDictionaryDefinition:
    dictionary_id: str
    name: str
    kind: str
    description: str | None
    source_path: str
    entries: list[TermDictionaryEntry]


class TermDictionaryRepository:
    def __init__(self, config_dir: Path | str, built_in_dir: Path | None = None) -> None:
        self.config_dir = Path(config_dir)
        self.built_in_dir = Path(built_in_dir) if built_in_dir is not None else Path(__file__).resolve().parent / "data"
        self._lock = RLock()
        self._definitions: list[TermDictionaryDefinition] = []
        self._entries: list[TermDictionaryEntry] = []
        self._entries_by_id: dict[str, TermDictionaryEntry] = {}
        self.reload()

    def reload(self) -> None:
        definitions = self._load_definitions(self.built_in_dir)
        if self.config_dir.exists():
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

    def list_entries(self) -> list[TermDictionaryEntry]:
        with self._lock:
            return list(self._entries)

    def get_term(self, term_id: str) -> TermDictionaryEntry | None:
        with self._lock:
            return self._entries_by_id.get(term_id)

    def count(self) -> dict[str, int]:
        with self._lock:
            return {
                "dictionaries": len(self._definitions),
                "entries": len(self._entries),
                "terms": sum(1 for entry in self._entries if entry.term_type != "unit"),
                "units": sum(1 for entry in self._entries if entry.term_type == "unit"),
            }

    def all_aliases(self) -> list[str]:
        aliases: list[str] = []
        for entry in self.list_entries():
            aliases.extend(entry.all_terms)
        return aliases

    def _load_definitions(self, root: Path) -> list[TermDictionaryDefinition]:
        if not root.exists():
            return []
        definitions: list[TermDictionaryDefinition] = []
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

    def _parse_definition(self, raw: dict[str, Any], path: Path) -> TermDictionaryDefinition:
        dictionary_id = str(raw.get("dictionary_id") or path.stem)
        name = str(raw.get("name") or dictionary_id)
        kind = str(raw.get("kind") or "term")
        description = raw.get("description")
        entries = [self._parse_entry(dictionary_id, name, kind, description, path, item) for item in raw.get("entries", [])]
        return TermDictionaryDefinition(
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
    ) -> TermDictionaryEntry:
        return TermDictionaryEntry(
            dictionary_id=dictionary_id,
            dictionary_name=dictionary_name,
            kind=kind,
            description=description,
            source_path=str(path),
            canonical_id=str(raw.get("canonical_id")),
            canonical_term=str(raw.get("canonical_term") or raw.get("canonical_id")),
            term_type=str(raw.get("term_type") or kind).lower(),
            language=str(raw.get("language") or "auto").lower(),
            aliases=[str(item) for item in raw.get("aliases", [])],
            synonyms=[str(item) for item in raw.get("synonyms", [])],
            domain_tags=[str(item) for item in raw.get("domain_tags", [])],
            normalized_unit=raw.get("normalized_unit"),
        )
