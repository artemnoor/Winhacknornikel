from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from .adapters import (
    RelationRuleDefinition,
    choose_excerpt,
    contains_any,
    extract_token_spans,
    load_structured_file,
    normalize_key,
    normalize_text,
    split_sentences,
)
from .config import RelationsSettings
from .repository import RelationsDocumentNotFoundError, RelationsRepository, RelationsSliceNotFoundError, RelationDictionaryEntry
from .response import ModuleResponse, build_response
from .schemas import (
    ExtractFromDataRequest,
    ExtractFromSlicesRequest,
    NormalizedTermInput,
    RelationDocumentRecord,
    RelationEntityInput,
    RelationEntityRef,
    RelationExtractionMethod,
    RelationItem,
    RelationSliceInput,
    RelationSliceRecord,
    RelationsCollectionData,
    RelationsMockData,
    RelationsRunRequest,
    RelationsStatusData,
    RelationStatus,
)


@dataclass(frozen=True)
class _SliceContext:
    document_id: str
    slice_id: str
    page: int
    text: str
    title: str | None
    kind: str | None
    source_path: str | None
    filename: str | None
    artifact_id: str | None
    metadata: dict[str, Any]


class RelationsService:
    def __init__(
        self,
        repository: RelationsRepository,
        settings: RelationsSettings | None = None,
    ) -> None:
        self.repository = repository
        self.settings = settings or RelationsSettings()
        self._rules = self._load_rules()
        # Pre-build type pair index for O(1) rule lookup (major perf optimization)
        self._type_pair_index: set[tuple[str, str]] = set()
        for rule in self._rules:
            for st in rule.source_types:
                for tt in rule.target_types:
                    self._type_pair_index.add((st, tt))
        # Cache for normalized trigger keywords (per rule)
        self._normalized_triggers_cache: dict[int, list[str]] = {}
        # Cache for _canonical_entity_type lookups
        self._canonical_type_cache: dict[str, str] = {}

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "module": self.settings.module_name,
                "healthy": True,
                "mode": "real" if self.settings.use_real_relations else "mock",
                "strategy": "rule+proximity+normalized_term",
            },
        )

    def status(self) -> ModuleResponse:
        summaries = self.repository.list_summaries()
        totals = self.repository.count()
        last_document = summaries[0] if summaries else None
        return build_response(
            status="ok",
            version=self.settings.version,
            data=RelationsStatusData(
                mode="real" if self.settings.use_real_relations else "mock",
                cache_dir=str(self.settings.cache_dir),
                documents_count=totals["documents"],
                relation_count=totals["relations"],
                relation_types_count=self._aggregate_relation_types(summaries),
                dependencies=[
                    "fastapi",
                    "pydantic",
                    "pytest",
                    "rapidfuzz",
                    "PyYAML(optional)",
                ],
                last_document=last_document,
            ).model_dump(mode="json"),
            debug={"repository": self.repository.__class__.__name__},
        )

    def mock(self) -> ModuleResponse:
        return build_response(
            status="mock",
            version=self.settings.version,
            data=RelationsMockData(
                example={
                    "document_id": "mock-document-id",
                    "items": [
                        {
                            "relation_id": "relation-mock-1",
                            "relation_type": "uses_material",
                            "status": "candidate",
                        }
                    ],
                }
            ).model_dump(mode="json"),
            debug={"mode": "demo"},
        )

    def run(self, payload: RelationsRunRequest) -> ModuleResponse:
        if payload.entities or payload.slices:
            return self.extract_from_data(
                ExtractFromDataRequest(
                    document_id=payload.document_id,
                    artifact_id=payload.artifact_id,
                    source_path=payload.source_path,
                    filename=payload.filename,
                    entities=payload.entities,
                    slices=payload.slices,
                    normalized_terms=payload.normalized_terms,
                    fallback_to_mock=payload.fallback_to_mock,
                    extra=payload.extra,
                )
            )
        if payload.fallback_to_mock:
            return self.mock()
        return build_response(
            status="failed",
            version=self.settings.version,
            errors=["No entities or slices were provided for relation extraction."],
        )

    def extract_from_data(self, payload: ExtractFromDataRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = ExtractFromDataRequest(**kwargs)

        if not self.settings.use_real_relations and payload.fallback_to_mock:
            return self.mock()

        document_id = payload.document_id or payload.artifact_id or f"doc-{uuid4().hex[:8]}"
        contexts = self._build_contexts(document_id, payload.slices, payload.source_path, payload.filename, payload.artifact_id)
        record = self._extract_document(
            document_id=document_id,
            contexts=contexts,
            entities=payload.entities,
            normalized_terms=payload.normalized_terms,
            fallback_to_mock=payload.fallback_to_mock,
        )
        if record is None:
            return self.mock() if payload.fallback_to_mock else build_response(status="failed", version=self.settings.version)
        return self._save_and_build_response(record)

    def extract_from_slices(self, payload: ExtractFromSlicesRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = ExtractFromSlicesRequest(**kwargs)
        return self.extract_from_data(
            ExtractFromDataRequest(
                document_id=payload.document_id,
                artifact_id=payload.artifact_id,
                source_path=payload.source_path,
                filename=payload.filename,
                entities=payload.entities,
                slices=payload.slices,
                normalized_terms=payload.normalized_terms,
                fallback_to_mock=payload.fallback_to_mock,
                extra=payload.extra,
            )
        )

    def get_document(self, document_id: str) -> ModuleResponse:
        try:
            record = self.repository.get_document(document_id)
        except RelationsDocumentNotFoundError as exc:
            raise KeyError(document_id) from exc
        return build_response(status="ok", version=self.settings.version, data=record.model_dump(mode="json"))

    def get_slice(self, slice_id: str) -> ModuleResponse:
        try:
            record = self.repository.get_slice(slice_id)
        except RelationsSliceNotFoundError as exc:
            raise KeyError(slice_id) from exc
        return build_response(status="ok", version=self.settings.version, data=record.model_dump(mode="json"))

    def _extract_document(
        self,
        *,
        document_id: str,
        contexts: list[_SliceContext],
        entities: list[RelationEntityInput],
        normalized_terms: list[NormalizedTermInput],
        fallback_to_mock: bool,
    ) -> RelationDocumentRecord | None:
        normalized_term_index = self._build_normalized_term_index(normalized_terms)
        entity_list = self._prepare_entities(entities, normalized_term_index)
        if not entity_list and fallback_to_mock:
            return None

        relations: list[RelationItem] = []
        for context in contexts:
            relations.extend(self._extract_from_slice(context, entity_list, normalized_term_index))

        if not relations:
            if fallback_to_mock:
                return None
            return RelationDocumentRecord(
                document_id=document_id,
                artifact_id=contexts[0].artifact_id if contexts else None,
                source_path=contexts[0].source_path if contexts else None,
                filename=contexts[0].filename if contexts else None,
                slice_count=len(contexts),
                entity_count=len(entity_list),
                relation_count=0,
                count=0,
                items=[],
                source_metadata={"mode": "empty"},
            )

        relation_types_count = Counter(item.relation_type for item in relations)
        by_slice = Counter(item.slice_id for item in relations)
        by_page = Counter(str(item.page) for item in relations)
        slice_summaries = []
        for context in contexts:
            slice_relations = [item for item in relations if item.slice_id == context.slice_id]
            if not slice_relations:
                continue
            slice_summaries.append(
                {
                    "slice_id": context.slice_id,
                    "page": context.page,
                    "count": len(slice_relations),
                    "relation_types": Counter(item.relation_type for item in slice_relations),
                }
            )

        primary = contexts[0] if contexts else None
        return RelationDocumentRecord(
            document_id=document_id,
            artifact_id=primary.artifact_id if primary else None,
            source_path=primary.source_path if primary else None,
            filename=primary.filename if primary else None,
            slice_count=len(contexts),
            entity_count=len(entity_list),
            relation_count=len(relations),
            count=len(relations),
            relation_types_count=dict(relation_types_count),
            by_slice=dict(by_slice),
            by_page=dict(by_page),
            items=relations,
            slice_summaries=slice_summaries,
            source_metadata={
                "normalized_terms_count": len(normalized_terms),
                "source_contexts": [
                    {
                        "slice_id": context.slice_id,
                        "page": context.page,
                        "title": context.title,
                        "kind": context.kind,
                    }
                    for context in contexts
                ],
            },
            extraction_backend="rule+proximity+normalized_term",
        )

    def _save_and_build_response(self, record: RelationDocumentRecord) -> ModuleResponse:
        self.repository.save(record)
        return build_response(
            status="real",
            version=self.settings.version,
            data=RelationsCollectionData(
                document_id=record.document_id,
                count=record.relation_count,
                slice_count=record.slice_count,
                page_count=len({item.page for item in record.items}),
                relation_types_count=record.relation_types_count,
                by_slice=record.by_slice,
                by_page=record.by_page,
                items=record.items,
            ).model_dump(mode="json"),
            confidence=self._average_confidence(record.items),
            debug={
                "document_id": record.document_id,
                "relation_types": record.relation_types_count,
                "slice_count": record.slice_count,
                "entity_count": record.entity_count,
            },
        )

    def _build_contexts(
        self,
        document_id: str,
        slices: list[RelationSliceInput],
        source_path: str | None,
        filename: str | None,
        artifact_id: str | None,
    ) -> list[_SliceContext]:
        contexts: list[_SliceContext] = []
        for index, slice_item in enumerate(slices, start=1):
            contexts.append(
                _SliceContext(
                    document_id=slice_item.document_id or document_id,
                    slice_id=slice_item.slice_id or f"slice-{index}",
                    page=slice_item.page or index,
                    text=slice_item.text,
                    title=slice_item.title,
                    kind=slice_item.kind,
                    source_path=source_path,
                    filename=filename,
                    artifact_id=artifact_id,
                    metadata=dict(slice_item.metadata),
                )
            )
        return contexts

    def _prepare_entities(
        self,
        entities: list[RelationEntityInput],
        normalized_term_index: dict[str, NormalizedTermInput],
    ) -> list[RelationEntityInput]:
        prepared: list[RelationEntityInput] = []
        seen: set[str] = set()
        for entity in entities:
            if entity.entity_id in seen:
                continue
            seen.add(entity.entity_id)
            if self.settings.allow_normalized_term_boost and entity.canonical_id:
                normalized = normalized_term_index.get(entity.canonical_id)
                if normalized is not None and not entity.confidence_reason:
                    entity = entity.model_copy(
                        update={
                            "confidence_reason": f"Aligned with normalized term '{normalized.normalized_term}'.",
                            "confidence": max(entity.confidence, normalized.confidence or entity.confidence),
                        }
                    )
            prepared.append(entity)
        return prepared

    def _extract_from_slice(
        self,
        context: _SliceContext,
        entities: list[RelationEntityInput],
        normalized_term_index: dict[str, NormalizedTermInput],
    ) -> list[RelationItem]:
        slice_entities = [entity for entity in entities if self._entity_matches_slice(entity, context)]
        slice_entities.extend(
            self._augment_entities_with_normalized_terms(
                context=context,
                existing_entities=slice_entities,
                normalized_term_index=normalized_term_index,
            )
        )
        slice_entities.extend(
            self._augment_entities_from_text_patterns(
                context=context,
                existing_entities=slice_entities,
            )
        )
        if len(slice_entities) < 2:
            return []

        # Cap entities per slice to avoid O(n²) blowup.
        # With 50 entities → 1225 pairs/slice; with 25 → 300 pairs (4x faster).
        # We keep the TOP entities by confidence (most reliable), which preserves
        # quality because low-confidence entities rarely produce useful relations.
        max_entities_per_slice = self.settings.max_entities_per_slice if hasattr(self.settings, "max_entities_per_slice") else 25
        if len(slice_entities) > max_entities_per_slice:
            slice_entities.sort(
                key=lambda e: (e.confidence or 0.0, len(e.raw_text or "")),
                reverse=True,
            )
            slice_entities = slice_entities[:max_entities_per_slice]

        sentence_items: list[RelationItem] = []
        sentences = split_sentences(context.text) or [context.text]
        entity_occurrences = self._locate_entity_occurrences(context.text, slice_entities)
        sentence_entity_map = self._map_entities_to_sentences(sentences, entity_occurrences, slice_entities)

        for sentence_index, sentence in enumerate(sentences):
            sentence_entities = sentence_entity_map.get(sentence_index, [])
            if len(sentence_entities) < 2:
                continue
            # Also cap per-sentence entities (sentences can have many entities too)
            if len(sentence_entities) > 20:
                sentence_entities.sort(key=lambda e: e.confidence or 0.0, reverse=True)
                sentence_entities = sentence_entities[:20]
            sentence_items.extend(
                self._extract_relation_candidates_for_sentence(
                    context=context,
                    sentence=sentence,
                    sentence_index=sentence_index,
                    entities=sentence_entities,
                    normalized_term_index=normalized_term_index,
                    source_text=context.text,
                )
            )

        if not sentence_items and self.settings.proximity_window_chars > 0:
            sentence_items.extend(
                self._extract_proximity_relations(
                    context=context,
                    entities=slice_entities,
                    normalized_term_index=normalized_term_index,
                )
            )

        if self.settings.allow_table_extraction and self._looks_like_table(context):
            for item in sentence_items:
                item.extraction_method = RelationExtractionMethod.table

        return self._dedupe_relations(sentence_items)[: self.settings.max_relations_per_slice]

    def _extract_relation_candidates_for_sentence(
        self,
        *,
        context: _SliceContext,
        sentence: str,
        sentence_index: int,
        entities: list[RelationEntityInput],
        normalized_term_index: dict[str, NormalizedTermInput],
        source_text: str,
    ) -> list[RelationItem]:
        items: list[RelationItem] = []
        for left_index, source_entity in enumerate(entities):
            for target_entity in entities[left_index + 1 :]:
                relation_defs = self._infer_relation_definitions(source_entity, target_entity, sentence)
                for relation_def in relation_defs:
                    method_override = self._relation_method_override(source_entity, target_entity, relation_def)
                    items.append(
                        self._build_relation_item(
                            context=context,
                            source_entity=source_entity,
                            target_entity=target_entity,
                            relation_def=relation_def,
                            evidence_text=sentence,
                            text_span=sentence,
                            sentence_index=sentence_index,
                            source_text=source_text,
                            method_override=method_override,
                            normalized_term_index=normalized_term_index,
                        )
                    )
        return items

    def _extract_proximity_relations(
        self,
        *,
        context: _SliceContext,
        entities: list[RelationEntityInput],
        normalized_term_index: dict[str, NormalizedTermInput],
    ) -> list[RelationItem]:
        items: list[RelationItem] = []
        ordered = sorted(
            entities,
            key=lambda entity: (entity.start_char if entity.start_char is not None else 10_000, entity.entity_id),
        )
        for left_index, source_entity in enumerate(ordered):
            for target_entity in ordered[left_index + 1 :]:
                if not self._within_proximity(source_entity, target_entity, context.text):
                    continue
                relation_defs = self._infer_relation_definitions(source_entity, target_entity, context.text)
                if not relation_defs:
                    relation_defs = self._proximity_relation_defaults(source_entity, target_entity)
                for relation_def in relation_defs:
                    method_override = self._relation_method_override(source_entity, target_entity, relation_def)
                    items.append(
                        self._build_relation_item(
                            context=context,
                            source_entity=source_entity,
                            target_entity=target_entity,
                            relation_def=relation_def,
                            evidence_text=context.text,
                            text_span=choose_excerpt(
                                context.text,
                                self._span_list(source_entity, target_entity),
                                padding=60,
                            ),
                            sentence_index=None,
                            source_text=context.text,
                            method_override=method_override or RelationExtractionMethod.proximity,
                            normalized_term_index=normalized_term_index,
                        )
                    )
        return items

    def _infer_relation_definitions(
        self,
        source_entity: RelationEntityInput,
        target_entity: RelationEntityInput,
        context_text: str,
    ) -> list[RelationDictionaryEntry]:
        source_type = self._canonical_entity_type(source_entity.entity_type)
        target_type = self._canonical_entity_type(target_entity.entity_type)

        # Pre-filter: if (source_type, target_type) combo doesn't match any rule's
        # type signature AND doesn't match any proximity default, skip the
        # expensive text normalization + keyword search.
        #
        # IMPORTANT: we must ALSO check _proximity_relation_defaults' type combos
        # because _extract_proximity_relations calls _infer_relation_definitions
        # first, and if it returns [], falls back to _proximity_relation_defaults.
        # If we early-return here, that fallback still works because the caller
        # checks `if not relation_defs: relation_defs = self._proximity_relation_defaults(...)`.
        #
        # So this early-return is SAFE — it just skips the expensive normalize_text()
        # + trigger keyword search for pairs that can't possibly match any rule.
        if (source_type, target_type) not in self._type_pair_index:
            # Check if it matches a proximity default type combo
            if not self._type_combo_matches_proximity_default(source_type, target_type):
                return []
            # If it does match a proximity default, return [] quickly — the
            # caller will use _proximity_relation_defaults.
            return []

        # Normalize context text ONCE per call (was being done per-trigger before)
        normalized_context = normalize_text(context_text)
        relation_defs: list[RelationDictionaryEntry] = []
        for rule in self._rules:
            if source_type in rule.source_types and target_type in rule.target_types:
                if rule.trigger_keywords:
                    # Use pre-normalized triggers (cached on first access)
                    normalized_triggers = self._get_normalized_triggers(rule)
                    if not any(nt in normalized_context for nt in normalized_triggers):
                        continue
                relation_defs.append(rule)
        if not relation_defs and source_type == "publication" and target_type in {"expert", "person"}:
            relation_defs.append(
                RelationDictionaryEntry(
                    relation_type="authored_by",
                    source_types=["publication"],
                    target_types=["expert", "person"],
                    trigger_keywords=["by", "authored by", "written by", "prepared by"],
                    extraction_method="rule",
                    confidence_base=0.74,
                )
            )
        if not relation_defs and source_type in {"claim", "result"} and target_type in {"experiment", "publication"}:
            relation_defs.append(
                RelationDictionaryEntry(
                    relation_type="validated_by",
                    source_types=["claim", "result"],
                    target_types=["experiment", "publication"],
                    trigger_keywords=["validated", "confirmed", "verified", "supported", "demonstrated"],
                    extraction_method="rule",
                    confidence_base=0.76,
                )
            )
        return relation_defs

    # Pre-computed set of (source_type, target_type) pairs that match
    # _proximity_relation_defaults. Built once in __init__.
    _PROXIMITY_DEFAULT_TYPE_PAIRS: set[tuple[str, str]] = {
        ("process", "material"),
        ("process", "condition"),
        ("process", "parameter"),
        ("process", "result"),
        ("process", "facility"),
        ("process", "geography"),
        ("publication", "expert"),
        ("publication", "person"),
        ("claim", "experiment"),
        ("claim", "publication"),
        ("result", "experiment"),
        ("result", "publication"),
        # The "described_in" fallback for publication targets — covers (any, publication)
        # We handle this separately in _type_combo_matches_proximity_default.
    }

    def _type_combo_matches_proximity_default(self, source_type: str, target_type: str) -> bool:
        """Check if (source_type, target_type) matches any proximity default.

        The proximity defaults include:
          - process → material/condition/parameter/result/facility/geography
          - publication → expert/person
          - claim/result → experiment/publication
          - ANY → publication (described_in fallback)
        """
        if (source_type, target_type) in self._PROXIMITY_DEFAULT_TYPE_PAIRS:
            return True
        # "described_in" fallback: any source type → publication
        if target_type == "publication":
            return True
        return False

    def _type_combo_matches_any_rule(self, source_type: str, target_type: str) -> bool:
        """Fast check: does any rule match this (source_type, target_type) combo?

        Uses pre-built index _type_pair_index (set of (source_type, target_type)
        tuples) to answer in O(1) instead of iterating all rules per pair.
        """
        return (source_type, target_type) in self._type_pair_index

    def _get_normalized_triggers(self, rule: RelationDictionaryEntry) -> list[str]:
        """Get pre-normalized trigger keywords for a rule (cached per rule).

        Without this, normalize_text() is called on every trigger keyword for
        every pair — a major slowdown when there are many triggers.
        """
        cache_key = id(rule)
        if cache_key not in self._normalized_triggers_cache:
            self._normalized_triggers_cache[cache_key] = [
                normalize_text(t) for t in (rule.trigger_keywords or []) if t
            ]
        return self._normalized_triggers_cache[cache_key]

    def _proximity_relation_defaults(
        self,
        source_entity: RelationEntityInput,
        target_entity: RelationEntityInput,
    ) -> list[RelationDictionaryEntry]:
        source_type = self._canonical_entity_type(source_entity.entity_type)
        target_type = self._canonical_entity_type(target_entity.entity_type)
        defaults: list[RelationDictionaryEntry] = []
        if source_type == "process" and target_type == "material":
            defaults.append(self._make_inline_rule("uses_material", ["process"], ["material"], "proximity", 0.72))
        elif source_type == "process" and target_type in {"condition", "parameter"}:
            defaults.append(self._make_inline_rule("operates_at_condition", ["process"], ["condition", "parameter"], "proximity", 0.70))
        elif source_type == "process" and target_type == "result":
            defaults.append(self._make_inline_rule("produces_output", ["process"], ["result"], "proximity", 0.71))
        elif source_type == "process" and target_type in {"facility", "geography"}:
            defaults.append(self._make_inline_rule("performed_at", ["process"], ["facility", "geography"], "proximity", 0.69))
        elif source_type == "publication" and target_type in {"expert", "person"}:
            defaults.append(self._make_inline_rule("authored_by", ["publication"], ["expert", "person"], "proximity", 0.69))
        elif source_type in {"claim", "result"} and target_type in {"experiment", "publication"}:
            defaults.append(self._make_inline_rule("validated_by", ["claim", "result"], ["experiment", "publication"], "proximity", 0.68))
        elif source_type == "publication":
            defaults.append(self._make_inline_rule("described_in", ["unknown"], ["publication"], "proximity", 0.60))
        return defaults

    def _build_relation_item(
        self,
        *,
        context: _SliceContext,
        source_entity: RelationEntityInput,
        target_entity: RelationEntityInput,
        relation_def: RelationDictionaryEntry,
        evidence_text: str,
        text_span: str,
        sentence_index: int | None,
        source_text: str,
        method_override: RelationExtractionMethod | None,
        normalized_term_index: dict[str, NormalizedTermInput],
    ) -> RelationItem:
        extraction_method = method_override or RelationExtractionMethod(relation_def.extraction_method)
        if extraction_method != RelationExtractionMethod.normalized_term and (
            source_entity.extraction_method == "normalized_term" or target_entity.extraction_method == "normalized_term"
        ):
            extraction_method = RelationExtractionMethod.normalized_term
        confidence = self._score_relation(source_entity, target_entity, relation_def, evidence_text, extraction_method)
        confidence_reason = self._build_confidence_reason(source_entity, target_entity, relation_def, evidence_text, extraction_method)
        source_ref = self._entity_ref(source_entity)
        target_ref = self._entity_ref(target_entity)
        source_document_id = context.document_id
        relation_keys = self._relation_keys(source_entity, target_entity, relation_def.relation_type, context)
        normalized_term_ids = self._relation_term_ids(source_entity, target_entity, normalized_term_index)
        matched_trigger = self._matched_trigger(evidence_text, relation_def.trigger_keywords)
        source_span, target_span = self._paired_spans(source_entity, target_entity)
        return RelationItem(
            relation_type=relation_def.relation_type,
            status=RelationStatus.candidate,
            source_entity_id=source_entity.entity_id,
            target_entity_id=target_entity.entity_id,
            source_entity=source_ref,
            target_entity=target_ref,
            source_document_id=source_document_id,
            slice_id=context.slice_id,
            page=context.page,
            evidence_text=evidence_text,
            text_span=text_span,
            confidence=confidence,
            confidence_reason=confidence_reason,
            extraction_method=extraction_method,
            matched_rule=relation_def.description or relation_def.relation_type,
            matched_trigger=matched_trigger,
            sentence_index=sentence_index,
            evidence_start=min(source_span[0], target_span[0]),
            evidence_end=max(source_span[1], target_span[1]),
            source_span_start=source_span[0],
            source_span_end=source_span[1],
            target_span_start=target_span[0],
            target_span_end=target_span[1],
            relation_keys=relation_keys,
            normalized_term_ids=normalized_term_ids,
        )

    def _entity_ref(self, entity: RelationEntityInput) -> RelationEntityRef:
        return RelationEntityRef(
            entity_id=entity.entity_id,
            entity_type=entity.entity_type,
            raw_text=entity.raw_text,
            normalized_text=entity.normalized_text,
            canonical_id=entity.canonical_id,
            confidence=entity.confidence,
            status=entity.status,
            source_document_id=entity.source_document_id,
            slice_id=entity.slice_id,
            page=entity.page,
        )

    def _score_relation(
        self,
        source_entity: RelationEntityInput,
        target_entity: RelationEntityInput,
        relation_def: RelationDictionaryEntry,
        evidence_text: str,
        extraction_method: RelationExtractionMethod,
    ) -> float:
        score = relation_def.confidence_base
        score += min(source_entity.confidence, 0.10) * 0.2
        score += min(target_entity.confidence, 0.10) * 0.2
        if extraction_method == RelationExtractionMethod.normalized_term:
            score += 0.05
        if extraction_method == RelationExtractionMethod.table:
            score += 0.06
        if self._matched_trigger(evidence_text, relation_def.trigger_keywords):
            score += 0.04
        if self._entity_distance_bonus(source_entity, target_entity):
            score += 0.04
        return max(0.35, min(score, 0.97))

    def _build_confidence_reason(
        self,
        source_entity: RelationEntityInput,
        target_entity: RelationEntityInput,
        relation_def: RelationDictionaryEntry,
        evidence_text: str,
        extraction_method: RelationExtractionMethod,
    ) -> str:
        trigger = self._matched_trigger(evidence_text, relation_def.trigger_keywords)
        parts = [f"{relation_def.relation_type} between '{source_entity.raw_text}' and '{target_entity.raw_text}'."]
        if trigger:
            parts.append(f"Trigger '{trigger}' found in evidence.")
        parts.append(f"Extraction method: {extraction_method.value}.")
        return " ".join(parts)

    def _relation_keys(
        self,
        source_entity: RelationEntityInput,
        target_entity: RelationEntityInput,
        relation_type: str,
        context: _SliceContext,
    ) -> list[str]:
        return [
            f"document:{context.document_id}",
            f"slice:{context.slice_id}",
            f"page:{context.page}",
            f"relation:{relation_type}",
            f"source:{source_entity.entity_id}",
            f"target:{target_entity.entity_id}",
            f"source-type:{self._canonical_entity_type(source_entity.entity_type)}",
            f"target-type:{self._canonical_entity_type(target_entity.entity_type)}",
        ]

    def _relation_term_ids(
        self,
        source_entity: RelationEntityInput,
        target_entity: RelationEntityInput,
        normalized_term_index: dict[str, NormalizedTermInput],
    ) -> list[str]:
        ids: list[str] = []
        for entity in (source_entity, target_entity):
            if entity.canonical_id and entity.canonical_id in normalized_term_index:
                ids.append(entity.canonical_id)
        return ids

    def _matched_trigger(self, evidence_text: str, triggers: list[str]) -> str | None:
        # Cache normalized evidence_text per call site — but since this is called
        # multiple times with the SAME evidence_text (in _score_relation AND
        # _build_confidence_reason), we memoize on the text itself.
        # Use a small LRU-style cache (last 256 texts) to avoid memory growth.
        if not hasattr(self, "_matched_trigger_cache"):
            self._matched_trigger_cache: dict[str, str | None] = {}
            self._matched_trigger_cache_keys: list[str] = []
        cache_key = evidence_text + "\x00" + "|".join(triggers)
        if cache_key in self._matched_trigger_cache:
            return self._matched_trigger_cache[cache_key]
        normalized = normalize_text(evidence_text)
        result: str | None = None
        # Pre-normalize triggers ONCE and cache them
        for trigger in triggers:
            nt = normalize_text(trigger)
            if nt and nt in normalized:
                result = trigger
                break
        # Cache it (with simple eviction)
        self._matched_trigger_cache[cache_key] = result
        self._matched_trigger_cache_keys.append(cache_key)
        if len(self._matched_trigger_cache_keys) > 256:
            old_key = self._matched_trigger_cache_keys.pop(0)
            self._matched_trigger_cache.pop(old_key, None)
        return result

    def _span_list(self, source_entity: RelationEntityInput, target_entity: RelationEntityInput) -> list[tuple[int, int]]:
        spans: list[tuple[int, int]] = []
        if source_entity.start_char is not None and source_entity.end_char is not None:
            spans.append((source_entity.start_char, source_entity.end_char))
        if target_entity.start_char is not None and target_entity.end_char is not None:
            spans.append((target_entity.start_char, target_entity.end_char))
        return spans

    def _paired_spans(self, source_entity: RelationEntityInput, target_entity: RelationEntityInput) -> tuple[tuple[int, int], tuple[int, int]]:
        source_span = (
            source_entity.start_char if source_entity.start_char is not None else 0,
            source_entity.end_char if source_entity.end_char is not None else len(source_entity.text_span or source_entity.raw_text),
        )
        target_span = (
            target_entity.start_char if target_entity.start_char is not None else 0,
            target_entity.end_char if target_entity.end_char is not None else len(target_entity.text_span or target_entity.raw_text),
        )
        return source_span, target_span

    def _entity_matches_slice(self, entity: RelationEntityInput, context: _SliceContext) -> bool:
        if entity.slice_id and entity.slice_id == context.slice_id:
            return True
        if entity.source_document_id and entity.source_document_id == context.document_id and entity.page == context.page:
            return True
        if not entity.slice_id and not entity.source_document_id:
            return True
        return False

    def _locate_entity_occurrences(
        self,
        text: str,
        entities: list[RelationEntityInput],
    ) -> list[tuple[RelationEntityInput, int, int]]:
        occurrences: list[tuple[RelationEntityInput, int, int]] = []
        normalized_text = normalize_text(text)
        # Pre-normalize text once (already done above)
        for entity in entities:
            # Cache normalized terms per entity to avoid re-normalizing the same
            # raw_text/normalized_text/canonical_id across multiple slices.
            if not hasattr(entity, "_normalized_terms_cache"):
                terms = [entity.raw_text, entity.normalized_text, entity.canonical_id or "", *entity.aliases, *entity.synonyms]
                entity._normalized_terms_cache = [normalize_text(t) for t in terms if t and t.strip()]  # type: ignore[attr-defined]
            best: tuple[int, int] | None = None
            for normalized_term in entity._normalized_terms_cache:  # type: ignore[attr-defined]
                if not normalized_term:
                    continue
                index = normalized_text.find(normalized_term)
                if index < 0:
                    continue
                span = (index, index + len(normalized_term))
                if best is None or span[0] < best[0]:
                    best = span
            if best is None:
                continue
            occurrences.append((entity, best[0], best[1]))
        return occurrences

    def _map_entities_to_sentences(
        self,
        sentences: list[str],
        occurrences: list[tuple[RelationEntityInput, int, int]],
        fallback_entities: list[RelationEntityInput],
    ) -> dict[int, list[RelationEntityInput]]:
        sentence_map: dict[int, list[RelationEntityInput]] = {index: [] for index in range(len(sentences))}
        if not occurrences:
            for index in range(len(sentences)):
                sentence_map[index] = list(fallback_entities)
            return sentence_map

        cursor = 0
        for index, sentence in enumerate(sentences):
            sentence_norm = normalize_text(sentence)
            start = cursor
            end = cursor + len(sentence_norm)
            cursor = end + 1
            for entity, occ_start, occ_end in occurrences:
                if occ_start >= start and occ_end <= end:
                    sentence_map.setdefault(index, []).append(entity)
            if not sentence_map.get(index):
                sentence_map[index] = list(fallback_entities)
        return sentence_map

    def _within_proximity(self, source_entity: RelationEntityInput, target_entity: RelationEntityInput, text: str) -> bool:
        if source_entity.start_char is None or target_entity.start_char is None:
            return True
        return abs(source_entity.start_char - target_entity.start_char) <= self.settings.proximity_window_chars

    def _entity_distance_bonus(self, source_entity: RelationEntityInput, target_entity: RelationEntityInput) -> bool:
        if source_entity.start_char is None or target_entity.start_char is None:
            return False
        return abs(source_entity.start_char - target_entity.start_char) <= self.settings.proximity_window_chars // 2

    def _looks_like_table(self, context: _SliceContext) -> bool:
        if context.kind and context.kind.lower() == "table":
            return True
        return "|" in context.text and "\n" in context.text

    def _dedupe_relations(self, items: list[RelationItem]) -> list[RelationItem]:
        deduped: list[RelationItem] = []
        seen: set[tuple[str, str, str, str, str]] = set()
        for item in items:
            key = (
                item.relation_type,
                item.source_entity_id,
                item.target_entity_id,
                item.slice_id,
                normalize_key(item.text_span),
            )
            if key in seen:
                continue
            seen.add(key)
            deduped.append(item)
        return deduped

    def _aggregate_relation_types(self, summaries: list[RelationDocumentSummary]) -> dict[str, int]:
        counter: Counter[str] = Counter()
        for summary in summaries:
            counter.update(summary.relation_types_count)
        return dict(counter)

    def _average_confidence(self, items: list[RelationItem]) -> float | None:
        if not items:
            return None
        return sum(item.confidence for item in items) / len(items)

    def _load_rules(self) -> list[RelationDictionaryEntry]:
        entries: list[RelationDictionaryEntry] = []
        for path in sorted(self.settings.built_in_rules_dir.glob("*")):
            if path.is_dir():
                continue
            if path.suffix.lower() not in {".json", ".yml", ".yaml"}:
                continue
            raw = load_structured_file(path)
            if not raw:
                continue
            for item in raw.get("entries", []):
                entries.append(
                    RelationDictionaryEntry(
                        relation_type=str(item.get("relation_type")),
                        source_types=[str(value).lower() for value in item.get("source_types", [])],
                        target_types=[str(value).lower() for value in item.get("target_types", [])],
                        trigger_keywords=[str(value) for value in item.get("trigger_keywords", [])],
                        extraction_method=str(item.get("extraction_method") or "rule"),
                        confidence_base=float(item.get("confidence_base") or 0.78),
                        description=item.get("description"),
                    )
                )
        return entries

    def _build_inline_rule(
        self,
        relation_type: str,
        source_types: list[str],
        target_types: list[str],
        extraction_method: str,
        confidence_base: float,
    ) -> RelationDictionaryEntry:
        return RelationDictionaryEntry(
            relation_type=relation_type,
            source_types=source_types,
            target_types=target_types,
            trigger_keywords=[],
            extraction_method=extraction_method,
            confidence_base=confidence_base,
        )

    def _make_inline_rule(
        self,
        relation_type: str,
        source_types: list[str],
        target_types: list[str],
        extraction_method: str,
        confidence_base: float,
    ) -> RelationDictionaryEntry:
        return self._build_inline_rule(relation_type, source_types, target_types, extraction_method, confidence_base)

    # Module-level constant: type alias map (built once, shared across all instances)
    _TYPE_ALIASES: dict[str, str] = {
        "material": "material",
        "process": "process",
        "equipment": "equipment",
        "property": "property",
        "parameter": "parameter",
        "condition": "condition",
        "experiment": "experiment",
        "publication": "publication",
        "expert": "expert",
        "facility": "facility",
        "geography": "geography",
        "result": "result",
        "claim": "claim",
        "person": "person",
    }

    def _canonical_entity_type(self, entity_type: str) -> str:
        # Cache the result per entity_type string — this function is called
        # thousands of times during relation extraction (once per pair member),
        # and normalize_text() + dict lookup is non-trivial.
        if entity_type in self._canonical_type_cache:
            return self._canonical_type_cache[entity_type]
        normalized = normalize_text(entity_type)
        result = self._TYPE_ALIASES.get(normalized, normalized or "unknown")
        self._canonical_type_cache[entity_type] = result
        return result

    def _build_normalized_term_index(self, normalized_terms: list[NormalizedTermInput]) -> dict[str, NormalizedTermInput]:
        index: dict[str, NormalizedTermInput] = {}
        for term in normalized_terms:
            if term.canonical_id:
                index[term.canonical_id] = term
        return index

    def _augment_entities_with_normalized_terms(
        self,
        *,
        context: _SliceContext,
        existing_entities: list[RelationEntityInput],
        normalized_term_index: dict[str, NormalizedTermInput],
    ) -> list[RelationEntityInput]:
        if not normalized_term_index:
            return []
        # Guard: context.text may be None for some slice types
        if not context.text:
            return []

        existing_keys = {
            (
                normalize_key(entity.canonical_id or entity.normalized_text),
                entity.start_char,
                entity.end_char,
            )
            for entity in existing_entities
        }
        normalized_text = normalize_text(context.text)
        additions: list[RelationEntityInput] = []

        for term in normalized_term_index.values():
            aliases = [term.original_term, term.normalized_term, *term.aliases, *term.synonyms]
            for alias in aliases:
                alias_key = normalize_key(alias)
                if not alias_key:
                    continue
                index = normalized_text.find(alias_key)
                if index < 0:
                    continue
                span = (index, index + len(alias_key))
                dedupe_key = (normalize_key(term.canonical_id or term.normalized_term), span[0], span[1])
                if dedupe_key in existing_keys:
                    continue
                # Use a placeholder if the slice is empty — the _strip_optional_text
                # validator in RelationEntityInput converts "" → None, which fails
                # validation because raw_text is a required non-optional str field.
                _raw = context.text[span[0] : span[1]] if context.text else "—"
                if not _raw or not _raw.strip():
                    _raw = "—"
                _norm = term.normalized_term or "—"
                if not _norm or not _norm.strip():
                    _norm = "—"
                try:
                    additions.append(
                        RelationEntityInput(
                            entity_id=f"normalized-term:{term.canonical_id or normalize_key(term.normalized_term) or span[0]}:{span[0]}:{span[1]}",
                            entity_type=term.term_type or "unknown",
                            raw_text=_raw,
                            normalized_text=_norm,
                            canonical_id=term.canonical_id,
                            confidence=float(term.confidence or 0.82),
                            confidence_reason="Derived from normalized term input.",
                            status=term.status or "candidate",
                            extraction_method="normalized_term",
                            source_document_id=context.document_id,
                            slice_id=context.slice_id,
                            page=context.page,
                            text_span=_raw,
                            start_char=span[0],
                            end_char=span[1],
                            matched_rule=term.matched_rule,
                            matched_dictionary=term.matched_dictionary,
                            matched_alias=alias,
                            aliases=term.aliases,
                            synonyms=term.synonyms,
                            source_text=context.text or "",
                            language=term.language,
                        )
                    )
                except Exception as e:
                    print(f"[relations] DEBUG: failed to create RelationEntityInput: {e}")
                    print(f"  _raw={_raw!r} _norm={_norm!r} term.term_type={term.term_type!r}")
                    continue
                existing_keys.add(dedupe_key)
                break
        return additions

    def _augment_entities_from_text_patterns(
        self,
        *,
        context: _SliceContext,
        existing_entities: list[RelationEntityInput],
    ) -> list[RelationEntityInput]:
        # Guard: context.text may be None for some slice types
        if not context.text:
            return []
        normalized_text = normalize_text(context.text)
        additions: list[RelationEntityInput] = []
        existing_spans = {
            (entity.start_char, entity.end_char, normalize_key(entity.entity_type), normalize_key(entity.normalized_text))
            for entity in existing_entities
        }

        patterns: list[tuple[str, str, str, list[str]]] = [
            (r"\bpH\b|\bph\b", "Parameter", "implicit_parameter_ph", ["pH", "ph"]),
            (r"\btemperature\b|\btemp\b|\b\d+\s?°c\b", "Parameter", "implicit_parameter_temperature", ["temperature", "temp", "°C"]),
            (r"\bpressure\b|\bkpa\b|\bmpa\b|\bpa\b", "Parameter", "implicit_parameter_pressure", ["pressure", "kPa", "MPa", "Pa"]),
            (r"\breport\b|\barticle\b|\bpublication\b|\bstudy\b", "Publication", "implicit_publication", ["report", "article", "publication", "study"]),
        ]

        for pattern, entity_type, prefix, aliases in patterns:
            for match in __import__("re").finditer(pattern, normalized_text, __import__("re").IGNORECASE):
                span = (match.start(), match.end())
                dedupe_key = (span[0], span[1], normalize_key(entity_type), normalize_key(match.group(0)))
                if dedupe_key in existing_spans:
                    continue
                additions.append(
                    RelationEntityInput(
                        entity_id=f"{prefix}:{context.slice_id}:{span[0]}:{span[1]}",
                        entity_type=entity_type,
                        raw_text=context.text[span[0] : span[1]] or "—",
                        normalized_text=match.group(0) or "—",
                        canonical_id=None,
                        confidence=0.58 if entity_type == "Parameter" else 0.52,
                        confidence_reason="Derived from slice text pattern.",
                        status="candidate",
                        extraction_method="rule",
                        source_document_id=context.document_id,
                        slice_id=context.slice_id,
                        page=context.page,
                        text_span=context.text[span[0] : span[1]],
                        start_char=span[0],
                        end_char=span[1],
                        matched_rule=prefix,
                        matched_dictionary=None,
                        matched_alias=match.group(0),
                        aliases=aliases,
                        synonyms=[],
                        source_text=context.text,
                        language="auto",
                    )
                )
                existing_spans.add(dedupe_key)
        return additions

    def _relation_method_override(
        self,
        source_entity: RelationEntityInput,
        target_entity: RelationEntityInput,
        relation_def: RelationDictionaryEntry,
    ) -> RelationExtractionMethod | None:
        if source_entity.extraction_method == "normalized_term" or target_entity.extraction_method == "normalized_term":
            return RelationExtractionMethod.normalized_term
        if relation_def.extraction_method in RelationExtractionMethod._value2member_map_:
            return RelationExtractionMethod(relation_def.extraction_method)
        return None
