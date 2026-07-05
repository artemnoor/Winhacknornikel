from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from .adapters import (
    clamp_score,
    confidence_level,
    estimate_proximity,
    has_number_or_unit,
    load_structured_file,
    normalize_text,
    text_contains_span,
    unique_by,
)
from .config import ConfidenceSettings
from .repository import ConfidenceDocumentNotFoundError, ConfidenceRepository, ConfidenceSliceNotFoundError
from .response import ModuleResponse, build_response
from .schemas import (
    ConfidenceAssessmentData,
    ConfidenceDocumentRecord,
    ConfidenceEntityInput,
    ConfidenceMockData,
    ConfidenceRelationInput,
    ConfidenceScoreItem,
    ConfidenceSliceInput,
    ConfidenceSummaryData,
    EvaluateConfidenceRequest,
    EvaluateEntitiesRequest,
    EvaluateRelationsRequest,
    NormalizedTermInput,
)


@dataclass(frozen=True)
class _SliceContext:
    document_id: str
    slice_id: str
    page: int
    text: str
    title: str | None


class ConfidenceService:
    def __init__(self, repository: ConfidenceRepository, settings: ConfidenceSettings | None = None) -> None:
        self.repository = repository
        self.settings = settings or ConfidenceSettings()

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "module": self.settings.module_name,
                "healthy": True,
                "mode": "real" if self.settings.use_real_confidence else "mock",
                "strategy": "scoring-only",
            },
        )

    def status(self) -> ModuleResponse:
        counts = self.repository.count()
        summaries = self.repository.list_summaries()
        last_document = ConfidenceDocumentRecord.model_validate(summaries[0]) if summaries else None
        confidence_levels = self._aggregate_confidence_levels(summaries)
        return build_response(
            status="ok",
            version=self.settings.version,
            data=ConfidenceSummaryData(
                mode="real" if self.settings.use_real_confidence else "mock",
                cache_dir=str(self.settings.cache_dir),
                documents_count=counts["documents"],
                item_count=counts["items"],
                entity_count=counts["entities"],
                relation_count=counts["relations"],
                confidence_levels=confidence_levels,
                dependencies=[
                    "fastapi",
                    "pydantic",
                    "pytest",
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
            data=ConfidenceMockData(
                example={
                    "document_id": "mock-document-id",
                    "entity_scores": [
                        {
                            "entity_id": "entity-mock-1",
                            "confidence": 92.5,
                            "confidence_level": "high",
                        }
                    ],
                }
            ).model_dump(mode="json"),
            debug={"mode": "demo"},
        )

    def run(self, payload: EvaluateConfidenceRequest) -> ModuleResponse:
        return self.evaluate(payload)

    def evaluate(self, payload: EvaluateConfidenceRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = EvaluateConfidenceRequest(**kwargs)

        if not self.settings.use_real_confidence and payload.fallback_to_mock:
            return self.mock()

        contexts = self._build_contexts(payload.document_id, payload.slices)
        entity_scores = self._score_entities(payload.entities, contexts, payload.normalized_terms)
        relation_scores = self._score_relations(payload.relations, contexts, payload.entities, payload.normalized_terms)
        record = self._build_record(payload, contexts, entity_scores, relation_scores)
        self.repository.save(record)
        return self._build_response(record)

    def evaluate_entities(self, payload: EvaluateEntitiesRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = EvaluateEntitiesRequest(**kwargs)
        request = EvaluateConfidenceRequest(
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
        result = self.evaluate(request)
        return result

    def evaluate_relations(self, payload: EvaluateRelationsRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = EvaluateRelationsRequest(**kwargs)
        request = EvaluateConfidenceRequest(
            document_id=payload.document_id,
            artifact_id=payload.artifact_id,
            source_path=payload.source_path,
            filename=payload.filename,
            entities=payload.entities,
            relations=payload.relations,
            slices=payload.slices,
            normalized_terms=payload.normalized_terms,
            fallback_to_mock=payload.fallback_to_mock,
            extra=payload.extra,
        )
        return self.evaluate(request)

    def get_document(self, document_id: str) -> ModuleResponse:
        try:
            record = self.repository.get_document(document_id)
        except ConfidenceDocumentNotFoundError as exc:
            raise KeyError(document_id) from exc
        return build_response(status="ok", version=self.settings.version, data=record.model_dump(mode="json"))

    def get_slice(self, slice_id: str) -> ModuleResponse:
        try:
            record = self.repository.get_slice(slice_id)
        except ConfidenceSliceNotFoundError as exc:
            raise KeyError(slice_id) from exc
        return build_response(status="ok", version=self.settings.version, data=record.model_dump(mode="json"))

    def _build_response(self, record: ConfidenceDocumentRecord) -> ModuleResponse:
        return build_response(
            status="real",
            version=self.settings.version,
            data=ConfidenceAssessmentData(
                document_id=record.document_id,
                item_count=record.item_count,
                entity_count=record.entity_count,
                relation_count=record.relation_count,
                average_confidence=record.average_confidence,
                confidence_levels=record.confidence_levels,
                entity_scores=record.entity_scores,
                relation_scores=record.relation_scores,
                items=record.items,
                by_slice=record.by_slice,
                by_page=record.by_page,
            ).model_dump(mode="json"),
            confidence=record.average_confidence,
            debug={
                "document_id": record.document_id,
                "entity_count": record.entity_count,
                "relation_count": record.relation_count,
                "confidence_levels": record.confidence_levels,
            },
        )

    def _build_contexts(self, document_id: str | None, slices: list[ConfidenceSliceInput]) -> list[_SliceContext]:
        contexts: list[_SliceContext] = []
        for index, slice_item in enumerate(slices, start=1):
            contexts.append(
                _SliceContext(
                    document_id=slice_item.document_id or document_id or f"doc-{uuid4().hex[:8]}",
                    slice_id=slice_item.slice_id or f"slice-{index}",
                    page=slice_item.page or index,
                    text=slice_item.text,
                    title=slice_item.title,
                )
            )
        return contexts

    def _score_entities(
        self,
        entities: list[ConfidenceEntityInput],
        contexts: list[_SliceContext],
        normalized_terms: list[NormalizedTermInput],
    ) -> list[ConfidenceScoreItem]:
        items: list[ConfidenceScoreItem] = []
        normalized_index = {term.canonical_id: term for term in normalized_terms if term.canonical_id}
        context_map = {context.slice_id: context for context in contexts}
        for entity in entities:
            context = context_map.get(entity.slice_id) or (contexts[0] if contexts else None)
            score, breakdown, reason = self._score_entity(entity, context, normalized_index)
            items.append(
                ConfidenceScoreItem(
                    item_type="entity",
                    item_id=entity.entity_id,
                    entity_id=entity.entity_id,
                    status=self._normalize_status(entity.status),
                    confidence=score,
                    confidence_level=confidence_level(score),
                    confidence_reason=reason,
                    score_breakdown=breakdown,
                    source_document_id=entity.source_document_id or (context.document_id if context else None),
                    slice_id=entity.slice_id,
                    page=entity.page,
                    raw_text=entity.raw_text,
                    normalized_text=entity.normalized_text,
                    canonical_id=entity.canonical_id,
                    extraction_method=entity.extraction_method,
                )
            )
        return items

    def _score_relations(
        self,
        relations: list[ConfidenceRelationInput],
        contexts: list[_SliceContext],
        entities: list[ConfidenceEntityInput],
        normalized_terms: list[NormalizedTermInput],
    ) -> list[ConfidenceScoreItem]:
        items: list[ConfidenceScoreItem] = []
        normalized_index = {term.canonical_id: term for term in normalized_terms if term.canonical_id}
        entity_index = {entity.entity_id: entity for entity in entities}
        context_map = {context.slice_id: context for context in contexts}
        for relation in relations:
            context = context_map.get(relation.slice_id) or (contexts[0] if contexts else None)
            source_entity = entity_index.get(relation.source_entity_id) or relation.source_entity
            target_entity = entity_index.get(relation.target_entity_id) or relation.target_entity
            score, breakdown, reason = self._score_relation(relation, source_entity, target_entity, context, normalized_index)
            items.append(
                ConfidenceScoreItem(
                    item_type="relation",
                    item_id=relation.relation_id,
                    relation_id=relation.relation_id,
                    status=self._normalize_status(relation.status),
                    confidence=score,
                    confidence_level=confidence_level(score),
                    confidence_reason=reason,
                    score_breakdown=breakdown,
                    source_document_id=relation.source_document_id or (context.document_id if context else None),
                    slice_id=relation.slice_id,
                    page=relation.page,
                    raw_text=relation.evidence_text,
                    normalized_text=relation.text_span,
                    canonical_id=relation.relation_type,
                    extraction_method=relation.extraction_method,
                )
            )
        return items

    def _score_entity(
        self,
        entity: ConfidenceEntityInput,
        context: _SliceContext | None,
        normalized_index: dict[str, NormalizedTermInput],
    ) -> tuple[float, dict[str, float], str]:
        base = self._normalize_base(entity.confidence)
        provenance = self._provenance_score(
            entity.source_document_id,
            entity.slice_id,
            entity.page,
            entity.text_span,
            entity.start_char,
            entity.end_char,
        )
        canonical_match = self._canonical_match_entity(entity, normalized_index)
        extraction = self._extraction_method_score(entity.extraction_method)
        text_quality = self._entity_text_quality(entity, context)
        proximity = self._entity_proximity_score(entity, context)
        numbers_units = self._numbers_units_score(entity.raw_text, entity.source_text, entity.entity_type)
        conflict_penalty = self._entity_conflict_penalty(entity)

        total = clamp_score(base + provenance + canonical_match + extraction + text_quality + proximity + numbers_units - conflict_penalty)
        breakdown = {
            "base": round(base, 2),
            "provenance": round(provenance, 2),
            "canonical_match": round(canonical_match, 2),
            "extraction_method": round(extraction, 2),
            "text_quality": round(text_quality, 2),
            "proximity": round(proximity, 2),
            "numbers_units": round(numbers_units, 2),
            "conflict_penalty": round(conflict_penalty, 2),
            "total": round(total, 2),
        }
        reason = self._compose_reason(
            entity.entity_id,
            breakdown,
            canonical_match > 0,
            numbers_units > 0,
            context is not None,
        )
        return total, breakdown, reason

    def _score_relation(
        self,
        relation: ConfidenceRelationInput,
        source_entity: ConfidenceEntityInput,
        target_entity: ConfidenceEntityInput,
        context: _SliceContext | None,
        normalized_index: dict[str, NormalizedTermInput],
    ) -> tuple[float, dict[str, float], str]:
        base = self._normalize_base(relation.confidence)
        provenance = self._provenance_score(
            relation.source_document_id,
            relation.slice_id,
            relation.page,
            relation.text_span,
            relation.source_span_start,
            relation.source_span_end,
        )
        canonical_match = self._canonical_match_relation(relation, source_entity, target_entity, normalized_index)
        extraction = self._extraction_method_score(relation.extraction_method)
        text_quality = self._relation_text_quality(relation, context)
        proximity = self._relation_proximity_score(relation, source_entity, target_entity, context)
        numbers_units = self._numbers_units_score(relation.evidence_text, relation.text_span, relation.relation_type)
        conflict_penalty = self._relation_conflict_penalty(relation, source_entity, target_entity)

        total = clamp_score(base + provenance + canonical_match + extraction + text_quality + proximity + numbers_units - conflict_penalty)
        breakdown = {
            "base": round(base, 2),
            "provenance": round(provenance, 2),
            "canonical_match": round(canonical_match, 2),
            "extraction_method": round(extraction, 2),
            "text_quality": round(text_quality, 2),
            "proximity": round(proximity, 2),
            "numbers_units": round(numbers_units, 2),
            "conflict_penalty": round(conflict_penalty, 2),
            "total": round(total, 2),
        }
        reason = self._compose_reason(
            relation.relation_id,
            breakdown,
            canonical_match > 0,
            numbers_units > 0,
            context is not None,
            relation=True,
        )
        return total, breakdown, reason

    def _normalize_base(self, confidence: float) -> float:
        if confidence <= 1.0:
            return confidence * 100.0
        return confidence

    def _provenance_score(
        self,
        source_document_id: str | None,
        slice_id: str | None,
        page: int | None,
        text_span: str | None,
        start_char: int | None,
        end_char: int | None,
    ) -> float:
        fields = [source_document_id, slice_id, page, text_span, start_char, end_char]
        present = sum(1 for field in fields if field not in (None, ""))
        if present == len(fields):
            return self.settings.provenance_weight
        if present >= 4:
            return self.settings.provenance_weight * 0.65
        if present >= 2:
            return self.settings.provenance_weight * 0.3
        return -self.settings.provenance_weight * 0.2

    def _canonical_match_entity(
        self,
        entity: ConfidenceEntityInput,
        normalized_index: dict[str, NormalizedTermInput],
    ) -> float:
        if entity.canonical_id and entity.canonical_id in normalized_index:
            normalized_term = normalized_index[entity.canonical_id]
            bonus = self.settings.canonical_weight
            if normalize_text(entity.normalized_text) == normalize_text(normalized_term.normalized_term):
                bonus += 3.0
            return bonus
        if entity.canonical_id:
            return self.settings.canonical_weight * 0.5
        return -self.settings.canonical_weight * 0.35

    def _canonical_match_relation(
        self,
        relation: ConfidenceRelationInput,
        source_entity: ConfidenceEntityInput,
        target_entity: ConfidenceEntityInput,
        normalized_index: dict[str, NormalizedTermInput],
    ) -> float:
        score = 0.0
        matched = 0
        for entity in (source_entity, target_entity):
            if entity.canonical_id and entity.canonical_id in normalized_index:
                score += self.settings.canonical_weight / 2
                matched += 1
        if matched == 2:
            score += 4.0
        if relation.matched_rule:
            score += 2.0
        if matched == 0 and not relation.matched_rule:
            score -= self.settings.canonical_weight * 0.2
        return score

    def _extraction_method_score(self, extraction_method: str) -> float:
        method = (extraction_method or "").strip().lower()
        mapping = {
            "dictionary": self.settings.extraction_weight,
            "normalized_term": self.settings.extraction_weight + 3.0,
            "rule": self.settings.extraction_weight * 0.7,
            "nlp": self.settings.extraction_weight * 0.8,
            "table": self.settings.extraction_weight * 0.6,
            "proximity": self.settings.extraction_weight * 0.5,
            "mock": 0.0,
        }
        return mapping.get(method, self.settings.extraction_weight * 0.4)

    def _entity_text_quality(self, entity: ConfidenceEntityInput, context: _SliceContext | None) -> float:
        if not entity.text_span:
            return -3.0
        score = 0.0
        if entity.source_text and text_contains_span(entity.source_text, entity.text_span):
            score += self.settings.text_quality_weight
        if context and text_contains_span(context.text, entity.text_span):
            score += 2.5
        if len(entity.text_span.strip()) >= 3:
            score += 1.5
        return score

    def _relation_text_quality(self, relation: ConfidenceRelationInput, context: _SliceContext | None) -> float:
        if not relation.text_span:
            return -3.0
        score = 0.0
        if relation.evidence_text and text_contains_span(relation.evidence_text, relation.text_span):
            score += self.settings.text_quality_weight
        if context and text_contains_span(context.text, relation.text_span):
            score += 2.5
        if relation.evidence_text and relation.text_span and relation.text_span.lower() in relation.evidence_text.lower():
            score += 1.0
        return score

    def _entity_proximity_score(self, entity: ConfidenceEntityInput, context: _SliceContext | None) -> float:
        if context is None or entity.start_char is None:
            return 0.0
        proximity = estimate_proximity(entity.start_char, 0)
        if entity.page is not None and entity.page == context.page:
            proximity += 2.0
        if entity.slice_id and entity.slice_id == context.slice_id:
            proximity += 2.0
        return proximity

    def _relation_proximity_score(
        self,
        relation: ConfidenceRelationInput,
        source_entity: ConfidenceEntityInput,
        target_entity: ConfidenceEntityInput,
        context: _SliceContext | None,
    ) -> float:
        score = 0.0
        if relation.slice_id and context and relation.slice_id == context.slice_id:
            score += 4.0
        if relation.page is not None and context and relation.page == context.page:
            score += 2.5
        if source_entity.page is not None and target_entity.page is not None and source_entity.page == target_entity.page:
            score += 1.5
        if source_entity.start_char is not None and target_entity.start_char is not None:
            score += estimate_proximity(source_entity.start_char, target_entity.start_char)
        return score

    def _numbers_units_score(self, primary_text: str | None, secondary_text: str | None, item_type: str) -> float:
        text = f"{primary_text or ''} {secondary_text or ''}".strip()
        if not text:
            return 0.0
        if has_number_or_unit(text):
            if item_type.lower() in {"parameter", "condition", "property", "relation", "uses_material", "operates_at_condition", "has_parameter", "has_property"}:
                return self.settings.numbers_weight
            return self.settings.numbers_weight * 0.5
        return 0.0

    def _entity_conflict_penalty(self, entity: ConfidenceEntityInput) -> float:
        penalty = 0.0
        if self._normalize_status(entity.status) == "unknown":
            penalty += self.settings.conflict_penalty * 0.5
        if entity.entity_type.lower() == "unknown":
            penalty += self.settings.conflict_penalty * 0.75
        if not entity.canonical_id:
            penalty += self.settings.conflict_penalty * 0.75
        return penalty

    def _relation_conflict_penalty(
        self,
        relation: ConfidenceRelationInput,
        source_entity: ConfidenceEntityInput,
        target_entity: ConfidenceEntityInput,
    ) -> float:
        penalty = 0.0
        if self._normalize_status(relation.status) == "unknown":
            penalty += self.settings.conflict_penalty * 0.4
        if source_entity.entity_id == target_entity.entity_id:
            penalty += self.settings.conflict_penalty
        if source_entity.entity_type.lower() == "unknown" or target_entity.entity_type.lower() == "unknown":
            penalty += self.settings.conflict_penalty * 0.3
        if not source_entity.canonical_id and not target_entity.canonical_id:
            penalty += self.settings.conflict_penalty * 0.2
        return penalty

    def _compose_reason(
        self,
        item_id: str,
        breakdown: dict[str, float],
        canonical_matched: bool,
        has_numbers_units: bool,
        has_context: bool,
        *,
        relation: bool = False,
    ) -> str:
        parts = [f"{'Relation' if relation else 'Entity'} {item_id} scored {breakdown['total']:.1f}/100."]
        if canonical_matched:
            parts.append("Canonical/normalized match boosted the score.")
        if has_numbers_units:
            parts.append("Numbers or units were detected in the evidence.")
        if has_context:
            parts.append("Provenance context was available.")
        if breakdown.get("conflict_penalty", 0.0) > 0:
            parts.append("Some uncertainty or conflict was detected.")
        return " ".join(parts)

    def _normalize_status(self, status: str | None) -> str:
        value = (status or "candidate").strip().lower()
        if value in {"candidate", "unknown"}:
            return value
        return "candidate"

    def _build_record(
        self,
        payload: EvaluateConfidenceRequest,
        contexts: list[_SliceContext],
        entity_scores: list[ConfidenceScoreItem],
        relation_scores: list[ConfidenceScoreItem],
    ) -> ConfidenceDocumentRecord:
        items = unique_by([*entity_scores, *relation_scores], "score_id")
        by_slice = Counter(item.slice_id for item in items if item.slice_id)
        by_page = Counter(str(item.page) for item in items if item.page is not None)
        levels = Counter(item.confidence_level for item in items)
        average = sum(item.confidence for item in items) / len(items) if items else None
        primary = contexts[0] if contexts else None
        return ConfidenceDocumentRecord(
            document_id=payload.document_id or (primary.document_id if primary else f"doc-{uuid4().hex[:8]}"),
            artifact_id=payload.artifact_id,
            source_path=payload.source_path,
            filename=payload.filename,
            request_id=None,
            entity_count=len(entity_scores),
            relation_count=len(relation_scores),
            item_count=len(items),
            slice_count=len({item.slice_id for item in items if item.slice_id}),
            average_confidence=average,
            confidence_levels=dict(levels),
            entity_scores=entity_scores,
            relation_scores=relation_scores,
            items=items,
            by_slice=dict(by_slice),
            by_page=dict(by_page),
            source_metadata={
                "source_contexts": [
                    {
                        "slice_id": context.slice_id,
                        "page": context.page,
                        "title": context.title,
                    }
                    for context in contexts
                ]
            },
        )

    def _aggregate_confidence_levels(self, summaries: list[dict[str, Any]]) -> dict[str, int]:
        counter: Counter[str] = Counter()
        for summary in summaries:
            counter.update(summary.get("confidence_levels") or {})
        return dict(counter)
