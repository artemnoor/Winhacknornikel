from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from .adapters import clamp_score, confidence_level, contains_conflict_markers, has_number_or_unit, normalize_text, score_has_penalty, unique
from .config import ValidationSettings
from .repository import ValidationDocumentNotFoundError, ValidationRepository, ValidationSliceNotFoundError
from .response import ModuleResponse, build_response
from .schemas import (
    EvaluateValidationRequest,
    NormalizedTermInput,
    ValidationConfidenceInput,
    ValidationDocumentRecord,
    ValidationDocumentSummary,
    ValidationEntityInput,
    ValidationItem,
    ValidationMockData,
    ValidationRelationInput,
    ValidationSliceInput,
    ValidationStatus,
    ValidationStatusData,
)


@dataclass(frozen=True)
class _SliceContext:
    document_id: str
    slice_id: str
    page: int
    text: str
    title: str | None


class ValidationService:
    def __init__(self, repository: ValidationRepository, settings: ValidationSettings | None = None) -> None:
        self.repository = repository
        self.settings = settings or ValidationSettings()

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "module": self.settings.module_name,
                "healthy": True,
                "mode": "real" if self.settings.use_real_validation else "mock",
                "strategy": "preliminary_status_only",
            },
        )

    def status(self) -> ModuleResponse:
        summaries = self.repository.list_summaries()
        counts = self.repository.count()
        last_document = ValidationDocumentSummary.model_validate(summaries[0]) if summaries else None
        return build_response(
            status="ok",
            version=self.settings.version,
            data=ValidationStatusData(
                mode="real" if self.settings.use_real_validation else "mock",
                cache_dir=str(self.settings.cache_dir),
                documents_count=counts["documents"],
                item_count=counts["items"],
                entity_count=counts["entities"],
                relation_count=counts["relations"],
                validation_status_counts=self._aggregate_status_counts(summaries),
                dependencies=[
                    "fastapi",
                    "pydantic",
                    "pytest",
                ],
                last_document=last_document,
            ).model_dump(mode="json"),
            debug={"repository": self.repository.__class__.__name__},
        )

    def mock(self) -> ModuleResponse:
        return build_response(
            status="mock",
            version=self.settings.version,
            data=ValidationMockData(
                example={
                    "document_id": "mock-document-id",
                    "validation_status": "needs_review",
                    "items": [
                        {
                            "item_type": "entity",
                            "item_id": "entity-mock-1",
                            "validation_status": "candidate",
                            "validation_reason": "mock example",
                        }
                    ],
                }
            ).model_dump(mode="json"),
            debug={"mode": "demo"},
        )

    def run(self, payload: EvaluateValidationRequest) -> ModuleResponse:
        return self.evaluate(payload)

    def evaluate(self, payload: EvaluateValidationRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = EvaluateValidationRequest(**kwargs)

        if not self.settings.use_real_validation and payload.fallback_to_mock:
            return self.mock()

        contexts = self._build_contexts(payload.document_id, payload.slices)
        confidence_index = self._build_confidence_index(payload.confidence_results)
        normalized_index = self._build_normalized_index(payload.normalized_terms)
        entity_items = [
            self._validate_entity(entity, confidence_index, contexts, normalized_index)
            for entity in payload.entities
        ]
        relation_items = [
            self._validate_relation(relation, confidence_index, contexts, normalized_index)
            for relation in payload.relations
        ]
        items = entity_items + relation_items
        record = self._build_record(payload, contexts, items, len(payload.confidence_results))
        self.repository.save(record)
        return self._build_response(record)

    def validate_entities(self, payload: EvaluateValidationRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = EvaluateValidationRequest(**kwargs)
        payload.relations = []
        return self.evaluate(payload)

    def validate_relations(self, payload: EvaluateValidationRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = EvaluateValidationRequest(**kwargs)
        payload.entities = []
        return self.evaluate(payload)

    def get_document(self, document_id: str) -> ModuleResponse:
        try:
            record = self.repository.get_document(document_id)
        except ValidationDocumentNotFoundError as exc:
            raise KeyError(document_id) from exc
        return build_response(status="ok", version=self.settings.version, data=record.model_dump(mode="json"))

    def get_slice(self, slice_id: str) -> ModuleResponse:
        try:
            record = self.repository.get_slice(slice_id)
        except ValidationSliceNotFoundError as exc:
            raise KeyError(slice_id) from exc
        return build_response(status="ok", version=self.settings.version, data=record.model_dump(mode="json"))

    def _build_response(self, record: ValidationDocumentRecord) -> ModuleResponse:
        return build_response(
            status="real",
            version=self.settings.version,
            data=record.model_dump(mode="json"),
            confidence=record.validation_status_counts.get("auto_supported", 0),
            debug={
                "document_id": record.document_id,
                "validation_status": record.validation_status.value,
                "required_review": record.required_review,
            },
        )

    def _build_contexts(self, document_id: str | None, slices: list[ValidationSliceInput]) -> list[_SliceContext]:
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

    def _build_confidence_index(self, items: list[ValidationConfidenceInput]) -> dict[str, ValidationConfidenceInput]:
        index: dict[str, ValidationConfidenceInput] = {}
        for item in items:
            index[item.item_id] = item
            if item.entity_id:
                index[item.entity_id] = item
            if item.relation_id:
                index[item.relation_id] = item
        return index

    def _build_normalized_index(self, terms: list[NormalizedTermInput]) -> dict[str, NormalizedTermInput]:
        index: dict[str, NormalizedTermInput] = {}
        for term in terms:
            if term.canonical_id:
                index[term.canonical_id] = term
            index[normalize_text(term.original_term)] = term
            index[normalize_text(term.normalized_term)] = term
        return index

    def _validate_entity(
        self,
        entity: ValidationEntityInput,
        confidence_index: dict[str, ValidationConfidenceInput],
        contexts: list[_SliceContext],
        normalized_index: dict[str, NormalizedTermInput],
    ) -> ValidationItem:
        confidence_item = confidence_index.get(entity.entity_id)
        return self._validate_core(
            item_type="entity",
            item_id=entity.entity_id,
            source_document_id=entity.source_document_id,
            slice_id=entity.slice_id,
            page=entity.page,
            text_span=entity.text_span,
            evidence_text=entity.source_text or entity.text_span,
            start_char=entity.start_char,
            end_char=entity.end_char,
            confidence=confidence_item.confidence if confidence_item else entity.confidence,
            confidence_level_value=confidence_item.confidence_level if confidence_item else confidence_level(entity.confidence),
            confidence_reason=confidence_item.confidence_reason if confidence_item else entity.confidence_reason,
            score_breakdown=confidence_item.score_breakdown if confidence_item else {},
            original_status=entity.status,
            entity_type=entity.entity_type,
            canonical_id=entity.canonical_id,
            raw_text=entity.raw_text,
            normalized_text=entity.normalized_text,
            extraction_method=entity.extraction_method,
            relation_type=None,
            source_entity_id=None,
            target_entity_id=None,
            contexts=contexts,
            normalized_index=normalized_index,
        )

    def _validate_relation(
        self,
        relation: ValidationRelationInput,
        confidence_index: dict[str, ValidationConfidenceInput],
        contexts: list[_SliceContext],
        normalized_index: dict[str, NormalizedTermInput],
    ) -> ValidationItem:
        confidence_item = confidence_index.get(relation.relation_id)
        return self._validate_core(
            item_type="relation",
            item_id=relation.relation_id,
            source_document_id=relation.source_document_id,
            slice_id=relation.slice_id,
            page=relation.page,
            text_span=relation.text_span,
            evidence_text=relation.evidence_text,
            start_char=relation.evidence_start,
            end_char=relation.evidence_end,
            confidence=confidence_item.confidence if confidence_item else relation.confidence,
            confidence_level_value=confidence_item.confidence_level if confidence_item else confidence_level(relation.confidence),
            confidence_reason=confidence_item.confidence_reason if confidence_item else relation.confidence_reason,
            score_breakdown=confidence_item.score_breakdown if confidence_item else {},
            original_status=relation.status,
            entity_type=None,
            canonical_id=None,
            raw_text=relation.evidence_text or relation.text_span,
            normalized_text=normalize_text(relation.evidence_text or relation.text_span),
            extraction_method=relation.extraction_method,
            relation_type=relation.relation_type,
            source_entity_id=relation.source_entity_id,
            target_entity_id=relation.target_entity_id,
            source_entity=relation.source_entity,
            target_entity=relation.target_entity,
            contexts=contexts,
            normalized_index=normalized_index,
            relation=relation,
        )

    def _validate_core(
        self,
        *,
        item_type: str,
        item_id: str,
        source_document_id: str | None,
        slice_id: str | None,
        page: int | None,
        text_span: str | None,
        evidence_text: str | None,
        start_char: int | None,
        end_char: int | None,
        confidence: float,
        confidence_level_value: str | None,
        confidence_reason: str | None,
        score_breakdown: dict[str, Any],
        original_status: str | None,
        entity_type: str | None,
        canonical_id: str | None,
        raw_text: str | None,
        normalized_text: str | None,
        extraction_method: str | None,
        relation_type: str | None,
        source_entity_id: str | None,
        target_entity_id: str | None,
        contexts: list[_SliceContext],
        normalized_index: dict[str, NormalizedTermInput],
        source_entity: ValidationRelationEntityRef | None = None,
        target_entity: ValidationRelationEntityRef | None = None,
        relation: ValidationRelationInput | None = None,
    ) -> ValidationItem:
        warnings: list[str] = []
        has_provenance = bool(source_document_id and slice_id and page is not None)
        if item_type == "relation":
            has_text = bool((text_span and text_span.strip()) or (evidence_text and evidence_text.strip()))
        else:
            has_text = bool((text_span and text_span.strip()) or (evidence_text and evidence_text.strip()))
        has_span = start_char is not None and end_char is not None and start_char < end_char
        if not has_provenance:
            warnings.append("missing provenance")
        if item_type == "relation":
            if not source_entity or not target_entity:
                warnings.append("missing linked entities")
            else:
                if not source_entity.entity_id or not target_entity.entity_id:
                    warnings.append("missing linked entity ids")
                if source_entity.canonical_id and source_entity.canonical_id == target_entity.canonical_id and relation_type != "described_in":
                    warnings.append("source and target canonical ids match")
                if source_entity.entity_id == target_entity.entity_id:
                    warnings.append("relation loops to same entity")
                if relation_type in {"uses_material", "has_parameter", "operates_at_condition"} and not has_number_or_unit(evidence_text or text_span):
                    warnings.append("relation may require numeric or unit evidence")
        else:
            if entity_type in {"Parameter", "Condition", "Result"} and not has_number_or_unit(raw_text or normalized_text):
                warnings.append("entity may require numeric or unit evidence")
        if not has_text:
            warnings.append("missing evidence text")
        if item_type == "entity" and not has_span and (text_span is not None or evidence_text is not None):
            warnings.append("missing text span")
        if confidence_reason and contains_conflict_markers(confidence_reason):
            warnings.append("confidence reason suggests conflict")
        if score_has_penalty(score_breakdown):
            warnings.append("confidence breakdown includes a penalty")

        normalized = normalize_text(normalized_text or raw_text or text_span or evidence_text)
        normalized_term = normalized_index.get(normalized)
        if canonical_id and normalized_term and normalized_term.canonical_id and normalized_term.canonical_id != canonical_id:
            warnings.append("normalized term canonical id mismatch")

        validation_status = self._decide_status(
            confidence=confidence,
            warnings=warnings,
            has_provenance=has_provenance,
            has_text=has_text,
            has_span=has_span,
            item_type=item_type,
            relation_type=relation_type,
        )
        required_review = validation_status != ValidationStatus.auto_supported
        suggested_next_action = self._suggest_next_action(validation_status)
        reason = self._build_reason(validation_status, confidence, warnings, confidence_reason)
        return ValidationItem(
            item_type=item_type,
            item_id=item_id,
            validation_status=validation_status,
            validation_reason=reason,
            validation_warnings=unique(warnings),
            required_review=required_review,
            suggested_next_action=suggested_next_action,
            confidence=clamp_score(confidence),
            confidence_level=confidence_level_value,
            confidence_reason=confidence_reason,
            score_breakdown=score_breakdown,
            source_document_id=source_document_id,
            slice_id=slice_id,
            page=page,
            text_span=text_span,
            evidence_text=evidence_text,
            start_char=start_char,
            end_char=end_char,
            source_entity_id=source_entity_id,
            target_entity_id=target_entity_id,
            entity_type=entity_type,
            relation_type=relation_type,
            canonical_id=canonical_id,
            raw_text=raw_text,
            normalized_text=normalized_text,
            original_status=original_status,
            extraction_method=extraction_method,
        )

    def _decide_status(
        self,
        *,
        confidence: float,
        warnings: list[str],
        has_provenance: bool,
        has_text: bool,
        has_span: bool,
        item_type: str,
        relation_type: str | None,
    ) -> ValidationStatus:
        if "missing provenance" in warnings or "missing evidence text" in warnings:
            return ValidationStatus.missing_evidence
        if any("conflict" in warning for warning in warnings):
            return ValidationStatus.conflict_suspected
        if item_type == "relation" and relation_type in {"uses_material", "has_parameter", "operates_at_condition"} and any(
            warning == "relation may require numeric or unit evidence" for warning in warnings
        ):
            return ValidationStatus.weak_evidence
        if item_type == "relation":
            if confidence >= self.settings.auto_supported_threshold and has_provenance and has_text and not warnings:
                return ValidationStatus.auto_supported
            if confidence >= self.settings.candidate_threshold and has_provenance and has_text and not warnings:
                return ValidationStatus.candidate
        if confidence >= self.settings.auto_supported_threshold and has_provenance and has_text and has_span and not warnings:
            return ValidationStatus.auto_supported
        if confidence >= self.settings.candidate_threshold and has_provenance and has_text and (has_span or item_type == "relation") and not warnings:
            return ValidationStatus.candidate
        if confidence >= self.settings.weak_threshold:
            return ValidationStatus.needs_review if warnings else ValidationStatus.candidate
        if confidence >= self.settings.missing_threshold:
            return ValidationStatus.weak_evidence
        return ValidationStatus.weak_evidence if has_provenance else ValidationStatus.missing_evidence

    def _suggest_next_action(self, status: ValidationStatus) -> str:
        return {
            ValidationStatus.auto_supported: "continue_to_contradictions",
            ValidationStatus.candidate: "continue_to_contradictions",
            ValidationStatus.needs_review: "send_to_expert_review",
            ValidationStatus.weak_evidence: "collect_more_evidence",
            ValidationStatus.missing_evidence: "collect_missing_evidence",
            ValidationStatus.conflict_suspected: "route_to_contradictions",
        }[status]

    def _build_reason(
        self,
        status: ValidationStatus,
        confidence: float,
        warnings: list[str],
        confidence_reason: str | None,
    ) -> str:
        base = confidence_reason or "Validation completed"
        if warnings:
            base = f"{base}; {warnings[0]}"
        return f"{status.value}: {base} (confidence={clamp_score(confidence)})"

    def _build_record(
        self,
        payload: EvaluateValidationRequest,
        contexts: list[_SliceContext],
        items: list[ValidationItem],
        confidence_count: int,
    ) -> ValidationDocumentRecord:
        document_id = payload.document_id or payload.artifact_id or (contexts[0].document_id if contexts else f"doc-{uuid4().hex[:8]}")
        by_slice: dict[str, int] = defaultdict(int)
        by_page: dict[str, int] = defaultdict(int)
        status_counts: Counter[str] = Counter(item.validation_status.value for item in items)
        for item in items:
            if item.slice_id:
                by_slice[item.slice_id] += 1
            if item.page is not None:
                by_page[str(item.page)] += 1
        overall_status = self._overall_status(status_counts, items)
        warnings = unique([warning for item in items for warning in item.validation_warnings])
        return ValidationDocumentRecord(
            document_id=document_id,
            artifact_id=payload.artifact_id,
            source_path=payload.source_path,
            filename=payload.filename,
            request_id=payload.extra.get("request_id"),
            item_count=len(items),
            entity_count=sum(1 for item in items if item.item_type == "entity"),
            relation_count=sum(1 for item in items if item.item_type == "relation"),
            confidence_count=confidence_count,
            validation_status=overall_status,
            validation_status_counts=dict(status_counts),
            validation_reason=self._overall_reason(overall_status, warnings, items),
            validation_warnings=warnings,
            required_review=overall_status != ValidationStatus.auto_supported,
            suggested_next_action=self._suggest_next_action(overall_status),
            items=items,
            by_slice=dict(by_slice),
            by_page=dict(by_page),
            source_metadata=dict(payload.extra),
        )

    def _overall_status(self, status_counts: Counter[str], items: list[ValidationItem]) -> ValidationStatus:
        if status_counts.get(ValidationStatus.missing_evidence.value):
            return ValidationStatus.missing_evidence
        if status_counts.get(ValidationStatus.conflict_suspected.value):
            return ValidationStatus.conflict_suspected
        if status_counts.get(ValidationStatus.weak_evidence.value):
            return ValidationStatus.weak_evidence
        if status_counts.get(ValidationStatus.needs_review.value):
            return ValidationStatus.needs_review
        if status_counts.get(ValidationStatus.candidate.value):
            return ValidationStatus.candidate
        if items and all(item.validation_status == ValidationStatus.auto_supported for item in items):
            return ValidationStatus.auto_supported
        return ValidationStatus.candidate

    def _overall_reason(self, status: ValidationStatus, warnings: list[str], items: list[ValidationItem]) -> str:
        if warnings:
            return f"{status.value}: {warnings[0]}"
        if items:
            return f"{status.value}: {len(items)} item(s) validated"
        return f"{status.value}: no items supplied"

    def _aggregate_status_counts(self, summaries: list[dict[str, Any]]) -> dict[str, int]:
        aggregate: Counter[str] = Counter()
        for summary in summaries:
            counts = summary.get("validation_status_counts")
            if isinstance(counts, dict):
                aggregate.update({str(key): int(value or 0) for key, value in counts.items()})
        return dict(aggregate)
