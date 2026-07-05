from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class ContradictionType(str, Enum):
    numeric_mismatch = "numeric_mismatch"
    unit_mismatch = "unit_mismatch"
    opposite_claim = "opposite_claim"
    different_condition = "different_condition"
    different_result = "different_result"
    effect_conflict = "effect_conflict"
    source_disagreement = "source_disagreement"
    duplicate_conflict = "duplicate_conflict"


class ContradictionSeverity(str, Enum):
    low = "low"
    medium = "medium"
    high = "high"


class ContradictionStatus(str, Enum):
    conflict_candidate = "conflict_candidate"
    needs_expert_review = "needs_expert_review"
    resolved = "resolved"
    dismissed = "dismissed"


class NormalizedTermInput(BaseModel):
    original_term: str
    normalized_term: str
    canonical_id: str | None = None
    term_type: str | None = None
    language: str | None = None
    aliases: list[str] = Field(default_factory=list)
    synonyms: list[str] = Field(default_factory=list)
    confidence: float | None = None
    matched_rule: str | None = None
    matched_dictionary: str | None = None
    status: str | None = None

    @field_validator("original_term", "normalized_term", "canonical_id", "term_type", "language", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class ContradictionEntityInput(BaseModel):
    entity_id: str
    entity_type: str
    status: str = "candidate"
    raw_text: str
    normalized_text: str
    canonical_id: str | None = None
    confidence: float = 0.0
    confidence_reason: str | None = None
    extraction_method: str = "mock"
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    text_span: str | None = None
    start_char: int | None = None
    end_char: int | None = None
    source_text: str | None = None
    language: str | None = None

    @field_validator(
        "entity_id",
        "entity_type",
        "status",
        "raw_text",
        "normalized_text",
        "canonical_id",
        "confidence_reason",
        "extraction_method",
        "source_document_id",
        "slice_id",
        "text_span",
        "source_text",
        "language",
        mode="before",
    )
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class ContradictionRelationEntityRef(BaseModel):
    entity_id: str
    entity_type: str
    status: str = "candidate"
    raw_text: str
    normalized_text: str
    canonical_id: str | None = None
    confidence: float = 0.0
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    text_span: str | None = None
    start_char: int | None = None
    end_char: int | None = None


class ContradictionRelationInput(BaseModel):
    relation_id: str
    relation_type: str
    status: str = "candidate"
    source_entity_id: str
    target_entity_id: str
    source_entity: ContradictionRelationEntityRef
    target_entity: ContradictionRelationEntityRef
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    evidence_text: str | None = None
    text_span: str | None = None
    confidence: float = 0.0
    confidence_reason: str | None = None
    extraction_method: str = "mock"
    matched_rule: str | None = None
    matched_trigger: str | None = None

    @field_validator(
        "relation_id",
        "relation_type",
        "status",
        "source_entity_id",
        "target_entity_id",
        "source_document_id",
        "slice_id",
        "evidence_text",
        "text_span",
        "confidence_reason",
        "extraction_method",
        "matched_rule",
        "matched_trigger",
        mode="before",
    )
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class ContradictionConfidenceInput(BaseModel):
    item_type: str
    item_id: str
    entity_id: str | None = None
    relation_id: str | None = None
    confidence: float = 0.0
    confidence_level: str | None = None
    confidence_reason: str | None = None
    score_breakdown: dict[str, Any] = Field(default_factory=dict)
    status: str | None = None
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    canonical_id: str | None = None
    extraction_method: str | None = None
    raw_text: str | None = None
    normalized_text: str | None = None

    @field_validator(
        "item_type",
        "item_id",
        "entity_id",
        "relation_id",
        "confidence_level",
        "confidence_reason",
        "status",
        "source_document_id",
        "slice_id",
        "canonical_id",
        "extraction_method",
        "raw_text",
        "normalized_text",
        mode="before",
    )
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class ContradictionValidationInput(BaseModel):
    validation_id: str
    item_type: str
    item_id: str
    validation_status: str
    validation_reason: str | None = None
    required_review: bool = True
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    confidence: float | None = None
    confidence_level: str | None = None


class ContradictionSliceInput(BaseModel):
    slice_id: str | None = None
    document_id: str | None = None
    page: int | None = None
    title: str | None = None
    text: str = ""
    kind: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("slice_id", "document_id", "title", "kind", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("text")
    @classmethod
    def _require_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("text is required")
        return value


class EvaluateContradictionsRequest(BaseModel):
    document_id: str | None = None
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    entities: list[ContradictionEntityInput] = Field(default_factory=list)
    relations: list[ContradictionRelationInput] = Field(default_factory=list)
    confidence_results: list[ContradictionConfidenceInput] = Field(default_factory=list)
    validation_results: list[ContradictionValidationInput] = Field(default_factory=list)
    slices: list[ContradictionSliceInput] = Field(default_factory=list)
    normalized_terms: list[NormalizedTermInput] = Field(default_factory=list)
    fallback_to_mock: bool = True
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("document_id", "artifact_id", "source_path", "filename", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class ContradictionItem(BaseModel):
    contradiction_id: str = Field(default_factory=lambda: f"contradiction-{uuid4().hex}")
    contradiction_type: ContradictionType
    status: ContradictionStatus = ContradictionStatus.conflict_candidate
    severity: ContradictionSeverity
    confidence: float
    confidence_level: str
    conflict_reason: str
    required_review: bool = True
    suggested_next_action: str = "send_to_expert_review"
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    conflicting_item_ids: list[str] = Field(default_factory=list)
    evidence_texts: list[str] = Field(default_factory=list)
    resolution: dict[str, Any] = Field(default_factory=dict)
    source_item_ids: list[str] = Field(default_factory=list)
    target_item_ids: list[str] = Field(default_factory=list)
    source_labels: list[str] = Field(default_factory=list)
    # Fact-normalizer annotations (populated by _filter_false_numeric_conflicts)
    contradiction_signature: str | None = None
    parameter_name: str | None = None
    parameter_type: str | None = None
    subject_text: str | None = None


class ContradictionSliceRecord(BaseModel):
    document_id: str
    slice_id: str
    page: int
    count: int
    items: list[ContradictionItem] = Field(default_factory=list)
    title: str | None = None
    source_text: str | None = None
    detected_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ContradictionDocumentSummary(BaseModel):
    document_id: str
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    contradiction_count: int = 0
    contradiction_type_counts: dict[str, int] = Field(default_factory=dict)
    severity_counts: dict[str, int] = Field(default_factory=dict)
    status_counts: dict[str, int] = Field(default_factory=dict)
    required_review: bool = True
    detected_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ContradictionDocumentRecord(BaseModel):
    document_id: str
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    request_id: str | None = None
    contradiction_count: int = 0
    contradiction_type_counts: dict[str, int] = Field(default_factory=dict)
    severity_counts: dict[str, int] = Field(default_factory=dict)
    status_counts: dict[str, int] = Field(default_factory=dict)
    required_review: bool = True
    items: list[ContradictionItem] = Field(default_factory=list)
    by_slice: dict[str, int] = Field(default_factory=dict)
    by_page: dict[str, int] = Field(default_factory=dict)
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    detected_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ContradictionsStatusData(BaseModel):
    mode: str
    cache_dir: str
    documents_count: int
    contradiction_count: int
    contradiction_type_counts: dict[str, int] = Field(default_factory=dict)
    severity_counts: dict[str, int] = Field(default_factory=dict)
    status_counts: dict[str, int] = Field(default_factory=dict)
    dependencies: list[str] = Field(default_factory=list)
    last_document: ContradictionDocumentSummary | None = None


class ContradictionsMockData(BaseModel):
    mode: str = "fallback"
    message: str = "contradictions module mock response"
    example: dict[str, Any] = Field(default_factory=dict)
