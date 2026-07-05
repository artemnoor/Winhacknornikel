from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class ValidationStatus(str, Enum):
    candidate = "candidate"
    needs_review = "needs_review"
    weak_evidence = "weak_evidence"
    missing_evidence = "missing_evidence"
    conflict_suspected = "conflict_suspected"
    auto_supported = "auto_supported"


class ValidationLanguageHint(str, Enum):
    auto = "auto"
    ru = "ru"
    en = "en"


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


class ValidationEntityInput(BaseModel):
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
    matched_rule: str | None = None
    matched_dictionary: str | None = None
    matched_alias: str | None = None
    aliases: list[str] = Field(default_factory=list)
    synonyms: list[str] = Field(default_factory=list)
    relation_keys: list[str] = Field(default_factory=list)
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
        "matched_rule",
        "matched_dictionary",
        "matched_alias",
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


class ValidationRelationEntityRef(BaseModel):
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


class ValidationRelationInput(BaseModel):
    relation_id: str
    relation_type: str
    status: str = "candidate"
    source_entity_id: str
    target_entity_id: str
    source_entity: ValidationRelationEntityRef
    target_entity: ValidationRelationEntityRef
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
    evidence_start: int | None = None
    evidence_end: int | None = None
    source_span_start: int | None = None
    source_span_end: int | None = None
    target_span_start: int | None = None
    target_span_end: int | None = None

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


class ValidationConfidenceInput(BaseModel):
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


class ValidationSliceInput(BaseModel):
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


class EvaluateValidationRequest(BaseModel):
    document_id: str | None = None
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    entities: list[ValidationEntityInput] = Field(default_factory=list)
    relations: list[ValidationRelationInput] = Field(default_factory=list)
    confidence_results: list[ValidationConfidenceInput] = Field(default_factory=list)
    slices: list[ValidationSliceInput] = Field(default_factory=list)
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


class ValidationItem(BaseModel):
    validation_id: str = Field(default_factory=lambda: f"validation-{uuid4().hex}")
    item_type: str
    item_id: str
    validation_status: ValidationStatus
    validation_reason: str
    validation_warnings: list[str] = Field(default_factory=list)
    required_review: bool = True
    suggested_next_action: str = "send_to_expert_review"
    confidence: float = 0.0
    confidence_level: str | None = None
    confidence_reason: str | None = None
    score_breakdown: dict[str, Any] = Field(default_factory=dict)
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    text_span: str | None = None
    evidence_text: str | None = None
    start_char: int | None = None
    end_char: int | None = None
    source_entity_id: str | None = None
    target_entity_id: str | None = None
    entity_type: str | None = None
    relation_type: str | None = None
    canonical_id: str | None = None
    raw_text: str | None = None
    normalized_text: str | None = None
    original_status: str | None = None
    extraction_method: str | None = None


class ValidationDocumentSummary(BaseModel):
    document_id: str
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    item_count: int = 0
    entity_count: int = 0
    relation_count: int = 0
    confidence_count: int = 0
    validation_status: ValidationStatus = ValidationStatus.candidate
    validation_status_counts: dict[str, int] = Field(default_factory=dict)
    validation_reason: str = ""
    required_review: bool = True
    suggested_next_action: str = "send_to_expert_review"
    validated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ValidationDocumentRecord(BaseModel):
    document_id: str
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    request_id: str | None = None
    item_count: int = 0
    entity_count: int = 0
    relation_count: int = 0
    confidence_count: int = 0
    validation_status: ValidationStatus = ValidationStatus.candidate
    validation_status_counts: dict[str, int] = Field(default_factory=dict)
    validation_reason: str = ""
    validation_warnings: list[str] = Field(default_factory=list)
    required_review: bool = True
    suggested_next_action: str = "send_to_expert_review"
    items: list[ValidationItem] = Field(default_factory=list)
    by_slice: dict[str, int] = Field(default_factory=dict)
    by_page: dict[str, int] = Field(default_factory=dict)
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    validated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ValidationSliceRecord(BaseModel):
    document_id: str
    slice_id: str
    page: int
    count: int
    items: list[ValidationItem] = Field(default_factory=list)
    title: str | None = None
    source_text: str | None = None
    validated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ValidationStatusData(BaseModel):
    mode: str
    cache_dir: str
    documents_count: int
    item_count: int
    entity_count: int
    relation_count: int
    validation_status_counts: dict[str, int] = Field(default_factory=dict)
    dependencies: list[str] = Field(default_factory=list)
    last_document: ValidationDocumentSummary | None = None


class ValidationMockData(BaseModel):
    mode: str = "fallback"
    message: str = "validation module mock response"
    example: dict[str, Any] = Field(default_factory=dict)
