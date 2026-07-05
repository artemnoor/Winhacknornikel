from __future__ import annotations

import os
import re
import json
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from rapidfuzz import fuzz

from .adapters import (
    build_alias_pattern,
    extract_rule_candidates,
    find_exact_matches,
    find_fuzzy_matches,
    lemmatize_russian_text,
    normalize_for_match,
)

# === Entity type unification map ===
# Maps lowercase/inconsistent types from term_normalization to the canonical
# CamelCase types used by the entities dictionary.
ENTITY_TYPE_UNIFICATION = {
    # term_normalization lowercase types → CamelCase canonical
    "metal": "Material",
    "compound": "Material",
    "solution": "Material",
    "material": "Material",
    "process": "Process",
    "unit": "Unit",
    # Already-correct CamelCase types (pass-through, but normalized for safety)
    "Material": "Material",
    "Process": "Process",
    "Equipment": "Equipment",
    "Property": "Property",
    "Parameter": "Parameter",
    "Condition": "Condition",
    "Experiment": "Experiment",
    "Publication": "Publication",
    "Facility": "Facility",
    "Geography": "Geography",
    "Result": "Result",
    "Claim": "Claim",
    "Expert": "Expert",
    "Unit": "Unit",
    "unknown": "Unknown",
    "Unknown": "Unknown",
}

# All valid canonical entity types (used for AI verification + filter sidebar)
CANONICAL_ENTITY_TYPES = [
    "Material",
    "Process",
    "Equipment",
    "Property",
    "Parameter",
    "Condition",
    "Experiment",
    "Publication",
    "Facility",
    "Geography",
    "Result",
    "Claim",
    "Expert",
    "Unit",
    "Unknown",
]


def unify_entity_type(raw_type: str | None) -> str:
    """Normalize entity type to canonical CamelCase form."""
    if not raw_type:
        return "Unknown"
    # Direct lookup
    if raw_type in ENTITY_TYPE_UNIFICATION:
        return ENTITY_TYPE_UNIFICATION[raw_type]
    # Case-insensitive fallback
    for key, val in ENTITY_TYPE_UNIFICATION.items():
        if key.lower() == raw_type.lower():
            return val
    # Unknown type → Unknown
    return "Unknown"
from .config import EntitiesSettings
from .repository import EntitiesDocumentNotFoundError, EntitiesRepository, EntityDictionaryEntry
from .response import ModuleResponse, build_response
from .schemas import (
    EntitiesCollectionData,
    EntitiesLanguageHint,
    EntitiesMockData,
    EntitiesRunRequest,
    EntitiesStatusData,
    EntityDocumentRecord,
    EntityDocumentSummary,
    EntityExtractionMethod,
    EntityItem,
    EntitySliceInput,
    EntitySliceRecord,
    EntityStatus,
    ExtractFromSlicesRequest,
    ExtractFromTextRequest,
    NormalizedTermInput,
)


@dataclass(frozen=True)
class _ExtractionContext:
    document_id: str
    slice_id: str
    page: int
    text: str
    title: str | None
    source_path: str | None
    filename: str | None
    artifact_id: str | None
    metadata: dict[str, Any]


class EntitiesService:
    def __init__(
        self,
        repository: EntitiesRepository,
        settings: EntitiesSettings | None = None,
    ) -> None:
        self.repository = repository
        self.settings = settings or EntitiesSettings()
        self._optional_spacy = self._load_spacy_backend()

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "module": self.settings.module_name,
                "healthy": True,
                "mode": "real" if self.settings.use_real_entities else "mock",
                "strategy": "dictionary+rules+optional_nlp",
            },
        )

    def status(self) -> ModuleResponse:
        summaries = self.repository.list_summaries()
        totals = self.repository.count()
        last_document = summaries[0] if summaries else None
        return build_response(
            status="ok",
            version=self.settings.version,
            data=EntitiesStatusData(
                mode="real" if self.settings.use_real_entities else "mock",
                cache_dir=str(self.settings.cache_dir),
                documents_count=totals["documents"],
                entity_count=totals["entities"],
                entity_types_count=self._aggregate_entity_types(summaries),
                dependencies=[
                    "fastapi",
                    "pydantic",
                    "pytest",
                    "rapidfuzz",
                    "pymorphy3",
                    "spacy(optional)",
                    "gliner(optional)",
                ],
                last_document=last_document,
            ).model_dump(mode="json"),
            debug={"repository": self.repository.__class__.__name__},
        )

    def mock(self) -> ModuleResponse:
        return build_response(
            status="mock",
            version=self.settings.version,
            data=EntitiesMockData(
                example={
                    "document_id": "mock-document-id",
                    "items": [
                        {
                            "entity_id": "entity-mock-1",
                            "entity_type": "Material",
                            "raw_text": "nickel",
                            "normalized_text": "nickel",
                            "canonical_id": "term:nickel",
                            "status": "confirmed",
                        }
                    ],
                }
            ).model_dump(mode="json"),
            debug={"mode": "demo"},
        )

    def run(self, payload: EntitiesRunRequest) -> ModuleResponse:
        if payload.text:
            return self.extract_from_text(
                ExtractFromTextRequest(
                    document_id=payload.document_id,
                    artifact_id=payload.artifact_id,
                    source_path=payload.source_path,
                    filename=payload.filename,
                    slice_id=payload.slice_id,
                    page=payload.page or 1,
                    text=payload.text,
                    normalized_terms=payload.normalized_terms,
                    language_hint=payload.language_hint,
                    fallback_to_mock=payload.fallback_to_mock,
                    extra=payload.extra,
                )
            )
        if payload.slices:
            return self.extract_from_slices(
                ExtractFromSlicesRequest(
                    document_id=payload.document_id,
                    artifact_id=payload.artifact_id,
                    source_path=payload.source_path,
                    filename=payload.filename,
                    normalized_terms=payload.normalized_terms,
                    slices=payload.slices,
                    language_hint=payload.language_hint,
                    fallback_to_mock=payload.fallback_to_mock,
                    extra=payload.extra,
                )
            )
        if payload.fallback_to_mock:
            return self.mock()
        return build_response(
            status="failed",
            version=self.settings.version,
            errors=["No text or slices were provided for entity extraction."],
        )

    def extract_from_text(self, payload: ExtractFromTextRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = ExtractFromTextRequest(**kwargs)

        if not self.settings.use_real_entities and payload.fallback_to_mock:
            return self.mock()

        context = _ExtractionContext(
            document_id=payload.document_id or payload.artifact_id or Path(payload.source_path or "").stem or f"doc-{uuid4().hex[:8]}",
            slice_id=payload.slice_id or f"slice-{uuid4().hex[:8]}",
            page=payload.page,
            text=payload.text,
            title=payload.filename,
            source_path=payload.source_path,
            filename=payload.filename,
            artifact_id=payload.artifact_id,
            metadata=dict(payload.extra),
        )
        result = self._extract_document(
            [context],
            normalized_terms=payload.normalized_terms,
            fallback_to_mock=payload.fallback_to_mock,
            language_hint=payload.language_hint.value,
        )
        if result is None:
            return self.mock() if payload.fallback_to_mock else build_response(status="failed", version=self.settings.version)
        return self._save_and_build_response(result)

    def extract_from_slices(self, payload: ExtractFromSlicesRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = ExtractFromSlicesRequest(**kwargs)

        if not self.settings.use_real_entities and payload.fallback_to_mock:
            return self.mock()

        document_id = payload.document_id or payload.artifact_id or f"doc-{uuid4().hex[:8]}"
        contexts = [
            _ExtractionContext(
                document_id=slice_item.document_id or document_id,
                slice_id=slice_item.slice_id or f"slice-{index + 1}",
                page=slice_item.page or index + 1,
                text=slice_item.text,
                title=slice_item.title,
                source_path=payload.source_path,
                filename=payload.filename,
                artifact_id=payload.artifact_id,
                metadata=dict(slice_item.metadata),
            )
            for index, slice_item in enumerate(payload.slices)
        ]
        result = self._extract_document(
            contexts,
            normalized_terms=payload.normalized_terms,
            fallback_to_mock=payload.fallback_to_mock,
            language_hint=payload.language_hint.value,
            document_id=document_id,
        )
        if result is None:
            return self.mock() if payload.fallback_to_mock else build_response(status="failed", version=self.settings.version)
        return self._save_and_build_response(result)

    def get_document(self, document_id: str) -> ModuleResponse:
        try:
            record = self.repository.get_document(document_id)
        except EntitiesDocumentNotFoundError as exc:
            raise KeyError(document_id) from exc
        return build_response(status="ok", version=self.settings.version, data=record.model_dump(mode="json"))

    def get_slice(self, slice_id: str) -> ModuleResponse:
        try:
            record = self.repository.get_slice(slice_id)
        except Exception as exc:
            from .repository import EntitiesSliceNotFoundError

            raise EntitiesSliceNotFoundError(slice_id) from exc
        return build_response(status="ok", version=self.settings.version, data=record.model_dump(mode="json"))

    def _extract_document(
        self,
        contexts: list[_ExtractionContext],
        *,
        normalized_terms: list[NormalizedTermInput],
        fallback_to_mock: bool,
        language_hint: str,
        document_id: str | None = None,
    ) -> EntityDocumentRecord | None:
        items: list[EntityItem] = []
        for context in contexts:
            items.extend(self._extract_context_entities(context, normalized_terms=normalized_terms, language_hint=language_hint))

        if not items:
            if fallback_to_mock:
                return None
            document_id = document_id or (contexts[0].document_id if contexts else f"doc-{uuid4().hex[:8]}")
            return EntityDocumentRecord(
                document_id=document_id,
                artifact_id=contexts[0].artifact_id if contexts else None,
                source_path=contexts[0].source_path if contexts else None,
                filename=contexts[0].filename if contexts else None,
                page_count=len({context.page for context in contexts}),
                slice_count=len({context.slice_id for context in contexts}),
                entity_count=0,
                count=0,
                items=[],
                source_metadata={"mode": "empty"},
            )

        # NOTE: AI verification is DISABLED in entities module — it's handled by the
        # dedicated entity_verifier stage in the pipeline. This prevents double LLM calls.
        # items = self._ai_verify_entity_types(items)

        document_id = document_id or items[0].source_document_id
        by_slice = Counter(item.slice_id for item in items)
        by_page = Counter(str(item.page) for item in items)
        entity_types_count = Counter(item.entity_type for item in items)
        slice_summaries = [
            {
                "slice_id": slice_id,
                "page": page,
                "count": count,
                "entity_types": Counter(item.entity_type for item in items if item.slice_id == slice_id),
            }
            for slice_id, count in by_slice.items()
            for page in sorted({item.page for item in items if item.slice_id == slice_id})[:1]
        ]
        record = EntityDocumentRecord(
            document_id=document_id,
            artifact_id=contexts[0].artifact_id if contexts else None,
            source_path=contexts[0].source_path if contexts else None,
            filename=contexts[0].filename if contexts else None,
            page_count=len({context.page for context in contexts}),
            slice_count=len({context.slice_id for context in contexts}),
            entity_count=len(items),
            count=len(items),
            entity_types_count=dict(entity_types_count),
            by_slice=dict(by_slice),
            by_page=dict(by_page),
            items=items,
            slice_summaries=slice_summaries,
            source_metadata={
                "language_hint": language_hint,
                "source_contexts": [
                    {
                        "slice_id": context.slice_id,
                        "page": context.page,
                        "title": context.title,
                    }
                    for context in contexts
                ],
            },
            extraction_backend="dictionary+rules+optional_nlp",
        )
        return record

    def _save_and_build_response(self, record: EntityDocumentRecord) -> ModuleResponse:
        self.repository.save(record)
        return build_response(
            status="real",
            version=self.settings.version,
            data=EntitiesCollectionData(
                document_id=record.document_id,
                count=record.entity_count,
                slice_count=record.slice_count,
                page_count=record.page_count,
                entity_types_count=record.entity_types_count,
                by_slice=record.by_slice,
                by_page=record.by_page,
                items=record.items,
            ).model_dump(mode="json"),
            confidence=self._average_confidence(record.items),
            debug={
                "document_id": record.document_id,
                "entity_types": record.entity_types_count,
                "slice_count": record.slice_count,
                "page_count": record.page_count,
                "optional_nlp": bool(self._optional_spacy),
            },
        )

    def _extract_context_entities(
        self,
        context: _ExtractionContext,
        *,
        normalized_terms: list[NormalizedTermInput],
        language_hint: str,
    ) -> list[EntityItem]:
        text = context.text
        candidates: list[dict[str, Any]] = []
        candidates.extend(self._extract_normalized_term_entities(context, normalized_terms=normalized_terms))
        candidates.extend(self._extract_dictionary_entities(context, text))
        candidates.extend(self._extract_optional_nlp_entities(context))
        candidates.extend(self._extract_rule_entities(context, text))
        candidates.extend(self._extract_generic_candidates(context, text))

        items: list[EntityItem] = []
        occupied_spans: list[tuple[int, int, float]] = []
        seen: set[tuple[str, int, int, str]] = set()
        for candidate in sorted(candidates, key=lambda item: (-float(item.get("confidence", 0.0)), int(item.get("start_char", 0)), -len(str(item.get("text_span", ""))))):
            span_key = (
                candidate["source_document_id"],
                int(candidate["start_char"]),
                int(candidate["end_char"]),
                str(candidate.get("canonical_id") or candidate["normalized_text"]),
            )
            if span_key in seen:
                continue
            if candidate.get("entity_type") == "unknown" and self._overlaps_stronger_entity(candidate, occupied_spans):
                continue
            seen.add(span_key)
            occupied_spans.append((int(candidate["start_char"]), int(candidate["end_char"]), float(candidate.get("confidence", 0.0))))
            items.append(
                self._candidate_to_entity(
                    candidate,
                    context=context,
                    language_hint=language_hint,
                )
            )

        return items[: self.settings.max_matches_per_slice]

    def _extract_normalized_term_entities(
        self,
        context: _ExtractionContext,
        *,
        normalized_terms: list[NormalizedTermInput],
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        if not normalized_terms:
            return items

        for term in normalized_terms:
            aliases = [term.original_term, term.normalized_term, *term.aliases, *term.synonyms]
            matches = find_exact_matches(context.text, aliases)
            if not matches:
                matches = find_fuzzy_matches(context.text, aliases, self.settings.fuzzy_threshold)
            for match in matches:
                items.append(
                    {
                        "entity_type": term.term_type or "unknown",
                        "status": "confirmed" if term.canonical_id else "candidate",
                        "raw_text": match["text_span"],
                        "normalized_text": term.normalized_term,
                        "canonical_id": term.canonical_id,
                        "confidence": max(0.88, float(term.confidence or 0.0), float(match.get("match_score", 0.0))),
                        "confidence_reason": f"Matched normalized term '{term.normalized_term}'{f' ({term.canonical_id})' if term.canonical_id else ''}.",
                        "extraction_method": EntityExtractionMethod.normalized_term.value,
                        "source_document_id": context.document_id,
                        "slice_id": context.slice_id,
                        "page": context.page,
                        "text_span": match["text_span"],
                        "start_char": match["start_char"],
                        "end_char": match["end_char"],
                        "matched_rule": term.matched_rule or "normalized_term",
                        "matched_dictionary": term.matched_dictionary,
                        "matched_alias": match["matched_alias"],
                        "aliases": term.aliases,
                        "synonyms": term.synonyms,
                        "source_text": context.text,
                        "language": term.language or None,
                    }
                )
        return items

    def _extract_dictionary_entities(self, context: _ExtractionContext, text: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for entry in self.repository.list_entries():
            aliases = entry.all_terms
            matches = find_exact_matches(text, aliases)
            if not matches:
                matches = find_fuzzy_matches(text, aliases, self.settings.fuzzy_threshold)
            for match in matches:
                normalized_text = entry.canonical_text
                items.append(
                    {
                        "entity_type": entry.entity_type,
                        "status": "confirmed",
                        "raw_text": match["text_span"],
                        "normalized_text": normalized_text,
                        "canonical_id": entry.canonical_id,
                        "confidence": max(0.84, match["match_score"] + entry.confidence_boost),
                        "confidence_reason": f"Matched dictionary alias '{match['matched_alias']}' from '{entry.dictionary_id}'.",
                        "extraction_method": EntityExtractionMethod.dictionary.value,
                        "source_document_id": context.document_id,
                        "slice_id": context.slice_id,
                        "page": context.page,
                        "text_span": match["text_span"],
                        "start_char": match["start_char"],
                        "end_char": match["end_char"],
                        "matched_rule": "dictionary_alias",
                        "matched_dictionary": entry.dictionary_id,
                        "matched_alias": match["matched_alias"],
                        "aliases": entry.aliases,
                        "synonyms": entry.synonyms,
                        "source_text": context.text,
                        "language": entry.language,
                    }
                )
        return items

    def _extract_optional_nlp_entities(self, context: _ExtractionContext) -> list[dict[str, Any]]:
        if self._optional_spacy is None:
            return []
        doc = self._optional_spacy(context.text)
        items: list[dict[str, Any]] = []
        label_map = {"PERSON": "Expert", "GPE": "Geography", "LOC": "Geography", "ORG": "Facility", "WORK_OF_ART": "Publication"}
        for ent in getattr(doc, "ents", []):
            entity_type = label_map.get(ent.label_)
            if entity_type is None:
                continue
            items.append(
                {
                    "entity_type": entity_type,
                    "status": "candidate",
                    "raw_text": ent.text,
                    "normalized_text": normalize_for_match(ent.text),
                    "canonical_id": None,
                    "confidence": 0.66,
                    "confidence_reason": f"spaCy entity '{ent.label_}' mapped to '{entity_type}'.",
                    "extraction_method": EntityExtractionMethod.nlp.value,
                    "source_document_id": context.document_id,
                    "slice_id": context.slice_id,
                    "page": context.page,
                    "text_span": ent.text,
                    "start_char": ent.start_char,
                    "end_char": ent.end_char,
                    "matched_rule": f"spacy:{ent.label_}",
                    "matched_dictionary": None,
                    "matched_alias": None,
                    "aliases": [],
                    "synonyms": [],
                    "source_text": context.text,
                    "language": "auto",
                }
            )
        return items

    def _extract_rule_entities(self, context: _ExtractionContext, text: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for candidate in extract_rule_candidates(text):
            items.append(
                {
                    "entity_type": candidate["entity_type"],
                    "status": "candidate" if candidate["confidence"] >= 0.5 else "unknown",
                    "raw_text": candidate["raw_text"],
                    "normalized_text": normalize_for_match(candidate["raw_text"]),
                    "canonical_id": None,
                    "confidence": candidate["confidence"],
                    "confidence_reason": f"Rule-based pattern '{candidate['matched_rule']}' matched.",
                    "extraction_method": EntityExtractionMethod.rule.value,
                    "source_document_id": context.document_id,
                    "slice_id": context.slice_id,
                    "page": context.page,
                    "text_span": candidate["text_span"],
                    "start_char": candidate["start_char"],
                    "end_char": candidate["end_char"],
                    "matched_rule": candidate["matched_rule"],
                    "matched_dictionary": None,
                    "matched_alias": None,
                    "aliases": [],
                    "synonyms": [],
                    "source_text": context.text,
                    "language": "auto",
                }
            )
        return items

    def _extract_generic_candidates(self, context: _ExtractionContext, text: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        token_pattern = re.compile(r"\b[A-ZА-Я]{2,}[-]?\d{0,6}\b", re.UNICODE)
        for match in token_pattern.finditer(text):
            items.append(
                {
                    "entity_type": "unknown",
                    "status": "candidate",
                    "raw_text": match.group(0),
                    "normalized_text": normalize_for_match(match.group(0)),
                    "canonical_id": None,
                    "confidence": 0.41,
                    "confidence_reason": "Detected as an acronym/identifier-like candidate token.",
                    "extraction_method": EntityExtractionMethod.rule.value,
                    "source_document_id": context.document_id,
                    "slice_id": context.slice_id,
                    "page": context.page,
                    "text_span": match.group(0),
                    "start_char": match.start(),
                    "end_char": match.end(),
                    "matched_rule": "generic_id_token",
                    "matched_dictionary": None,
                    "matched_alias": None,
                    "aliases": [],
                    "synonyms": [],
                    "source_text": context.text,
                    "language": "auto",
                }
            )
        return items

    def _candidate_to_entity(self, candidate: dict[str, Any], *, context: _ExtractionContext, language_hint: str) -> EntityItem:
        confidence = float(candidate.get("confidence", 0.0))
        status = candidate.get("status") or ("confirmed" if confidence >= 0.8 else "candidate" if confidence >= 0.5 else "unknown")
        if isinstance(status, str):
            status = EntityStatus(status if status in EntityStatus._value2member_map_ else "unknown")
        # === UNIFY entity type to canonical CamelCase form ===
        raw_entity_type = str(candidate.get("entity_type") or "unknown")
        entity_type = unify_entity_type(raw_entity_type)
        # Preserve original type for debugging/AI review
        original_entity_type = raw_entity_type if raw_entity_type != entity_type else None
        canonical_id = candidate.get("canonical_id")
        normalized_text = str(candidate.get("normalized_text") or candidate.get("raw_text") or "")
        relation_keys = [
            f"document:{context.document_id}",
            f"slice:{context.slice_id}",
            f"page:{context.page}",
            f"type:{entity_type.lower()}",
            f"normalized:{canonical_id or normalized_text.lower()}",
        ]
        return EntityItem(
            entity_type=entity_type,
            status=status,
            raw_text=str(candidate.get("raw_text") or candidate.get("text_span") or ""),
            normalized_text=normalized_text,
            canonical_id=canonical_id if canonical_id else None,
            confidence=confidence,
            confidence_reason=str(candidate.get("confidence_reason") or ""),
            extraction_method=EntityExtractionMethod(candidate.get("extraction_method") or "rule"),
            source_document_id=context.document_id,
            slice_id=context.slice_id,
            page=context.page,
            text_span=str(candidate.get("text_span") or candidate.get("raw_text") or ""),
            start_char=int(candidate.get("start_char") or 0),
            end_char=int(candidate.get("end_char") or 0),
            matched_rule=candidate.get("matched_rule"),
            matched_dictionary=candidate.get("matched_dictionary"),
            matched_alias=candidate.get("matched_alias"),
            aliases=list(candidate.get("aliases") or []),
            synonyms=list(candidate.get("synonyms") or []),
            relation_keys=relation_keys,
            source_text=candidate.get("source_text"),
            language=str(candidate.get("language") or language_hint),
        )

    def _ai_verify_entity_types(self, items: list[EntityItem]) -> list[EntityItem]:
        """AI verification layer: send NEW (non-dictionary) entities to LLM
        for type verification. Only checks entities that:
          - Were NOT matched by dictionary (no canonical_id) OR
          - Have confidence < 0.7 OR
          - Have entity_type == "Unknown"
        Dictionary-confirmed entities (canonical_id present, confidence >= 0.7) are trusted
        and NOT sent to AI (they're "old" — already verified by dictionary).

        Uses Pollinations (free, no API key) as primary LLM provider.
        Falls back to Yandex GPT if Pollinations fails and YANDEX_API_KEY is set.

        Returns the items list with potentially corrected entity_type fields.
        """
        if not items:
            return items

        # Select entities to verify (NEW entities only)
        to_verify = []
        verify_indices = []
        for i, item in enumerate(items):
            is_dictionary_confirmed = (
                item.canonical_id is not None
                and item.confidence >= 0.7
                and item.extraction_method.value == "normalized_term"
            )
            if is_dictionary_confirmed:
                continue  # trust dictionary
            if item.entity_type == "Unknown" or item.confidence < 0.7 or not item.canonical_id:
                to_verify.append({
                    "entity_id": item.entity_id,
                    "raw_text": item.raw_text,
                    "normalized_text": item.normalized_text,
                    "current_type": item.entity_type,
                    "context": (item.source_text or "")[:200],
                    "page": item.page,
                })
                verify_indices.append(i)

        if not to_verify:
            return items  # nothing to verify

        # Batch: send up to 20 entities at a time (Pollinations has token + rate limits)
        BATCH_SIZE = 20
        corrections: dict[str, str] = {}  # entity_id → corrected_type

        import time as _time
        for batch_start in range(0, len(to_verify), BATCH_SIZE):
            batch = to_verify[batch_start : batch_start + BATCH_SIZE]
            try:
                batch_corrections = self._call_yandex_gpt_for_verification(batch)
                corrections.update(batch_corrections)
            except Exception:
                # If AI fails, skip this batch — keep original types
                continue
            # Rate limit: Pollinations allows 1 concurrent request per IP
            # Wait between batches to avoid 429 Queue full
            if batch_start + BATCH_SIZE < len(to_verify):
                _time.sleep(3)

        # Apply corrections
        if corrections:
            for i, item in enumerate(items):
                if item.entity_id in corrections:
                    new_type = corrections[item.entity_id]
                    if new_type != item.entity_type and new_type in CANONICAL_ENTITY_TYPES:
                        # Update the item's entity_type
                        old_type = item.entity_type
                        item = item.model_copy(update={
                            "entity_type": new_type,
                            "confidence_reason": f"{item.confidence_reason} | AI verified: {old_type} → {new_type}",
                            "extraction_method": EntityExtractionMethod("nlp"),
                        })
                        items[i] = item

        return items

    def _call_yandex_gpt_for_verification(self, batch: list[dict[str, Any]]) -> dict[str, str]:
        """Call LLM to verify entity types for a batch of entities.

        Uses Pollinations (free, no API key) as primary provider.
        Falls back to Yandex GPT if YANDEX_API_KEY is set and Pollinations fails.

        Returns dict: entity_id → corrected_entity_type
        """
        # Build the prompt
        entities_json = json.dumps(batch, ensure_ascii=False, indent=2)
        prompt = f"""Ты — эксперт по металлургии и химической переработке руд.
Тебе дан список сущностей, извлечённых из научного отчёта.
Для каждой сущности проверь, правильно ли определён её тип.

Допустимые типы сущностей (ТОЛЬКО из этого списка):
- Material — материалы: металлы (nickel, copper, cobalt), соединения (SO2, H2SO4), растворы (catholyte), руды
- Process — технологические процессы: heap leaching, flotation, smelting, electrowinning
- Equipment — оборудование: autoclave, furnace, scrubber, filter
- Property — физико-химические свойства: pH, плотность, вязкость
- Parameter — измеряемые параметры со значениями: температура 80°C, давление 1.5 MPa, концентрация 150 г/л
- Condition — условия процесса: oxidizing, reducing, acidic
- Experiment — эксперименты и испытания: pilot test, lab experiment
- Publication — публикации: report, article, paper, study
- Facility — предприятия и установки: Norilsk MMC, Kola MMC
- Geography — географические объекты: Norilsk, Talnakh, Kola, Taimyr
- Result — результаты: recovery, yield, extraction, emission
- Claim — утверждения и выводы: claim, indicates, demonstrates
- Expert — люди (эксперты, авторы): Dr. Smith, Professor Ivanov
- Unit — единицы измерения: mg/L, g/t, ppm, °C
- Unknown — неопределённый тип (если не подходит ни один из выше)

Сущности для проверки (JSON):
{entities_json}

Верни ТОЛЬКО JSON-массив, где каждый элемент: {{"entity_id": "...", "corrected_type": "..."}}
Не добавляй никаких пояснений, только JSON-массив.

Важные правила:
1. Если текущий тип уже правильный — верни его же.
2. Если "Nickel" или "Cu" имеют тип "metal" — это "Material".
3. Если "SO2" или "диоксид серы" имеют тип "compound" — это "Material".
4. Если "catholyte" имеет тип "solution" — это "Material".
5. Если "heap leaching" имеет тип "process" (lowercase) — это "Process".
6. Если сущность — число с единицей (80°C, 1.5 MPa) — это "Parameter".
7. Если "RAG", "DEMO", "НИИ" — это акронимы без контекста — оставь "Unknown".
"""

        # Try Pollinations first (free, no API key needed)
        try:
            text = self._call_pollinations_llm(prompt)
            if text:
                return self._parse_llm_verification_response(text)
        except Exception:
            pass

        # Fall back to Yandex GPT if configured
        api_key = os.getenv("YANDEX_API_KEY")
        folder_id = os.getenv("YANDEX_FOLDER_ID")
        if not api_key or not folder_id:
            return {}

        model_uri = f"gpt://{folder_id}/yandexgpt-5-lite"
        url = "https://llm.api.cloud.yandex.net/foundationModels/v1/completion"

        payload = json.dumps({
            "modelUri": model_uri,
            "completionOptions": {"temperature": 0.1, "maxTokens": "2000"},
            "messages": [
                {"role": "system", "text": "Ты — строгий JSON-генератор. Возвращаешь только валидный JSON."},
                {"role": "user", "text": prompt},
            ],
        }, ensure_ascii=False)

        # Call Yandex GPT via curl
        escaped_payload = payload.replace("'", "'\\''")
        cmd = (
            f"curl -s --connect-timeout 10 --max-time 60 -X POST '{url}' "
            f"-H 'Authorization: Bearer {api_key}' "
            f"-H 'x-folder-id: {folder_id}' "
            f"-H 'Content-Type: application/json' "
            f"-d '{escaped_payload}'"
        )

        result = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, timeout=70
        )

        if result.returncode != 0:
            raise RuntimeError(f"curl failed: {result.stderr[:200]}")

        data = json.loads(result.stdout)
        text = data.get("result", {}).get("alternatives", [{}])[0].get("message", {}).get("text", "")

        return self._parse_llm_verification_response(text)

    def _call_pollinations_llm(self, prompt: str) -> str:
        """Call Pollinations Text AI (free, no API key).

        Uses the OpenAI-compatible POST endpoint.
        Rate limit: 1 concurrent request per IP (anonymous tier).
        Retries on 429 Queue full with exponential backoff.
        """
        url = "https://text.pollinations.ai/openai"
        payload = json.dumps({
            "model": "openai",
            "messages": [
                {"role": "system", "content": "Ты — строгий JSON-генератор. Возвращаешь только валидный JSON, без пояснений."},
                {"role": "user", "content": prompt},
            ],
        }, ensure_ascii=False)

        escaped_payload = payload.replace("'", "'\\''")
        cmd = (
            f"curl -s --connect-timeout 15 --max-time 90 -X POST '{url}' "
            f"-H 'Content-Type: application/json' "
            f"-d '{escaped_payload}'"
        )

        # Retry up to 3 times on rate limit (429)
        import time as _time
        for attempt in range(3):
            result = subprocess.run(
                cmd, shell=True, capture_output=True, text=True, timeout=95
            )

            if result.returncode != 0:
                raise RuntimeError(f"Pollinations curl failed: {result.stderr[:200]}")

            # Check for 429 Queue full
            if "Queue full" in result.stdout or '"status":429' in result.stdout:
                # Wait and retry
                _time.sleep(5 + attempt * 5)
                continue

            try:
                data = json.loads(result.stdout)
                return data.get("choices", [{}])[0].get("message", {}).get("content", "")
            except json.JSONDecodeError:
                # Maybe it returned plain text
                return result.stdout.strip()

        return ""  # all retries failed

    def _parse_llm_verification_response(self, text: str) -> dict[str, str]:
        """Parse LLM response into entity_id → corrected_type dict."""
        if not text:
            return {}

        text = text.strip()
        # Strip markdown code fences
        if text.startswith("```"):
            lines = text.split("\n")
            text = "\n".join(lines[1:-1] if lines[-1].startswith("```") else lines[1:])

        try:
            corrections_list = json.loads(text)
        except json.JSONDecodeError:
            # Try to find JSON array in the text
            match = re.search(r'\[.*\]', text, re.DOTALL)
            if match:
                try:
                    corrections_list = json.loads(match.group(0))
                except json.JSONDecodeError:
                    return {}
            else:
                return {}

        corrections: dict[str, str] = {}
        for item in corrections_list:
            if isinstance(item, dict) and "entity_id" in item and "corrected_type" in item:
                eid = item["entity_id"]
                ctype = item["corrected_type"]
                if ctype in CANONICAL_ENTITY_TYPES:
                    corrections[eid] = ctype

        return corrections

    def _aggregate_entity_types(self, summaries: list[EntityDocumentSummary]) -> dict[str, int]:
        counter: Counter[str] = Counter()
        for summary in summaries:
            counter.update(summary.entity_types_count)
        return dict(counter)

    def _average_confidence(self, items: list[EntityItem]) -> float | None:
        if not items:
            return None
        return sum(item.confidence for item in items) / len(items)

    def _overlaps_stronger_entity(self, candidate: dict[str, Any], occupied_spans: list[tuple[int, int, float]]) -> bool:
        start = int(candidate.get("start_char", 0))
        end = int(candidate.get("end_char", 0))
        confidence = float(candidate.get("confidence", 0.0))
        for occupied_start, occupied_end, occupied_confidence in occupied_spans:
            overlaps = start < occupied_end and end > occupied_start
            if overlaps and occupied_confidence >= confidence:
                return True
        return False

    def _load_spacy_backend(self):
        if self.settings.nlp_backend == "mock":
            return None
        try:  # pragma: no cover - optional dependency
            import spacy
        except Exception:
            return None

        if self.settings.spacy_model:
            try:
                return spacy.load(self.settings.spacy_model)
            except Exception:
                return None
        return None
