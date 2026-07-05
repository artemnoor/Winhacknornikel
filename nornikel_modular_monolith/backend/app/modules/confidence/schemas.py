from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class ConfidenceLanguageHint(str, Enum):
    auto = "auto"
    ru = "ru"
    en = "en"


class ConfidenceEntityInput(BaseModel):
    entity_id: str
    entity_type: str
    raw_text: str
    normalized_text: str
    canonical_id: str | None = None
    confidence: float = 0.0
    confidence_reason: str | None = None
    extraction_method: str = "mock"
    status: str = "candidate"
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
    source_text: str | None = None
    language: str | None = None

    @field_validator(
        "entity_id",
        "entity_type",
        "raw_text",
        "normalized_text",
        "canonical_id",
        "confidence_reason",
        "extraction_method",
        "status",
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


class ConfidenceRelationEntityRef(BaseModel):
    entity_id: str
    entity_type: str
    raw_text: str
    normalized_text: str
    canonical_id: str | None = None
    confidence: float = 0.0
    status: str = "candidate"
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    text_span: str | None = None
    start_char: int | None = None
    end_char: int | None = None


class ConfidenceRelationInput(BaseModel):
    relation_id: str
    relation_type: str
    status: str = "candidate"
    source_entity_id: str
    target_entity_id: str
    source_entity: ConfidenceRelationEntityRef
    target_entity: ConfidenceRelationEntityRef
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    evidence_text: str = ""
    text_span: str = ""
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


class ConfidenceSliceInput(BaseModel):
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


class EvaluateConfidenceRequest(BaseModel):
    document_id: str | None = None
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    entities: list[ConfidenceEntityInput] = Field(default_factory=list)
    relations: list[ConfidenceRelationInput] = Field(default_factory=list)
    slices: list[ConfidenceSliceInput] = Field(default_factory=list)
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


class EvaluateEntitiesRequest(BaseModel):
    document_id: str | None = None
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    entities: list[ConfidenceEntityInput] = Field(default_factory=list)
    slices: list[ConfidenceSliceInput] = Field(default_factory=list)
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


class EvaluateRelationsRequest(BaseModel):
    document_id: str | None = None
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    entities: list[ConfidenceEntityInput] = Field(default_factory=list)
    relations: list[ConfidenceRelationInput] = Field(default_factory=list)
    slices: list[ConfidenceSliceInput] = Field(default_factory=list)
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


class ConfidenceScoreItem(BaseModel):
    score_id: str = Field(default_factory=lambda: f"score-{uuid4().hex}")
    item_type: str
    item_id: str
    entity_id: str | None = None
    relation_id: str | None = None
    status: str = "candidate"
    confidence: float
    confidence_level: str
    confidence_reason: str
    score_breakdown: dict[str, float] = Field(default_factory=dict)
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    raw_text: str | None = None
    normalized_text: str | None = None
    canonical_id: str | None = None
    extraction_method: str | None = None


class ConfidenceDocumentRecord(BaseModel):
    document_id: str
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    request_id: str | None = None
    entity_count: int = 0
    relation_count: int = 0
    item_count: int = 0
    slice_count: int = 0
    average_confidence: float | None = None
    confidence_levels: dict[str, int] = Field(default_factory=dict)
    entity_scores: list[ConfidenceScoreItem] = Field(default_factory=list)
    relation_scores: list[ConfidenceScoreItem] = Field(default_factory=list)
    items: list[ConfidenceScoreItem] = Field(default_factory=list)
    by_slice: dict[str, int] = Field(default_factory=dict)
    by_page: dict[str, int] = Field(default_factory=dict)
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ConfidenceSliceRecord(BaseModel):
    document_id: str
    slice_id: str
    page: int
    count: int
    average_confidence: float | None = None
    items: list[ConfidenceScoreItem] = Field(default_factory=list)
    title: str | None = None
    source_text: str | None = None
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ConfidenceSummaryData(BaseModel):
    mode: str
    cache_dir: str
    documents_count: int
    item_count: int
    entity_count: int
    relation_count: int
    confidence_levels: dict[str, int] = Field(default_factory=dict)
    dependencies: list[str] = Field(default_factory=list)
    last_document: ConfidenceDocumentRecord | None = None


class ConfidenceMockData(BaseModel):
    mode: str = "fallback"
    message: str = "confidence module mock response"
    example: dict[str, Any] = Field(default_factory=dict)


class ConfidenceAssessmentData(BaseModel):
    document_id: str
    item_count: int
    entity_count: int
    relation_count: int
    average_confidence: float | None = None
    confidence_levels: dict[str, int] = Field(default_factory=dict)
    entity_scores: list[ConfidenceScoreItem] = Field(default_factory=list)
    relation_scores: list[ConfidenceScoreItem] = Field(default_factory=list)
    items: list[ConfidenceScoreItem] = Field(default_factory=list)
    by_slice: dict[str, int] = Field(default_factory=dict)
    by_page: dict[str, int] = Field(default_factory=dict)
