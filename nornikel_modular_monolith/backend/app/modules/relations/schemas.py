from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class RelationStatus(str, Enum):
    candidate = "candidate"
    unknown = "unknown"


class RelationExtractionMethod(str, Enum):
    rule = "rule"
    proximity = "proximity"
    table = "table"
    normalized_term = "normalized_term"
    llm = "llm"
    llm_cross_slice = "llm_cross_slice"
    mock = "mock"


class RelationLanguageHint(str, Enum):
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


class RelationEntityInput(BaseModel):
    entity_id: str
    entity_type: str
    raw_text: str
    normalized_text: str
    canonical_id: str | None = None
    confidence: float = 0.0
    confidence_reason: str | None = None
    status: str = "candidate"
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
        "raw_text",
        "normalized_text",
        "canonical_id",
        "confidence_reason",
        "status",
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


class RelationSliceInput(BaseModel):
    slice_id: str | None = None
    document_id: str | None = None
    page: int | None = None
    title: str | None = None
    text: str = ""
    kind: str | None = None
    entities: list[RelationEntityInput] = Field(default_factory=list)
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


class ExtractFromDataRequest(BaseModel):
    document_id: str | None = None
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    entities: list[RelationEntityInput] = Field(default_factory=list)
    slices: list[RelationSliceInput] = Field(default_factory=list)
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


class ExtractFromSlicesRequest(BaseModel):
    document_id: str | None = None
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    entities: list[RelationEntityInput] = Field(default_factory=list)
    slices: list[RelationSliceInput] = Field(default_factory=list)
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

    @field_validator("slices")
    @classmethod
    def _require_slices(cls, value: list[RelationSliceInput]) -> list[RelationSliceInput]:
        if not value:
            raise ValueError("slices are required")
        return value


class RelationsRunRequest(BaseModel):
    document_id: str | None = None
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    entities: list[RelationEntityInput] = Field(default_factory=list)
    slices: list[RelationSliceInput] = Field(default_factory=list)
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


class RelationEntityRef(BaseModel):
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


class RelationItem(BaseModel):
    relation_id: str = Field(default_factory=lambda: f"relation-{uuid4().hex}")
    relation_type: str
    status: RelationStatus = RelationStatus.candidate
    source_entity_id: str
    target_entity_id: str
    source_entity: RelationEntityRef
    target_entity: RelationEntityRef
    source_document_id: str
    slice_id: str
    page: int
    evidence_text: str
    text_span: str
    confidence: float
    confidence_reason: str
    extraction_method: RelationExtractionMethod
    matched_rule: str | None = None
    matched_trigger: str | None = None
    sentence_index: int | None = None
    evidence_start: int | None = None
    evidence_end: int | None = None
    source_span_start: int | None = None
    source_span_end: int | None = None
    target_span_start: int | None = None
    target_span_end: int | None = None
    relation_keys: list[str] = Field(default_factory=list)
    normalized_term_ids: list[str] = Field(default_factory=list)


class RelationSliceRecord(BaseModel):
    document_id: str
    slice_id: str
    page: int
    count: int
    items: list[RelationItem] = Field(default_factory=list)
    title: str | None = None
    source_text: str | None = None
    extracted_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class RelationDocumentSummary(BaseModel):
    document_id: str
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    slice_count: int = 0
    entity_count: int = 0
    relation_count: int = 0
    relation_types_count: dict[str, int] = Field(default_factory=dict)
    extracted_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class RelationDocumentRecord(BaseModel):
    document_id: str
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    request_id: str | None = None
    slice_count: int = 0
    entity_count: int = 0
    relation_count: int = 0
    count: int = 0
    relation_types_count: dict[str, int] = Field(default_factory=dict)
    by_slice: dict[str, int] = Field(default_factory=dict)
    by_page: dict[str, int] = Field(default_factory=dict)
    items: list[RelationItem] = Field(default_factory=list)
    slice_summaries: list[dict[str, Any]] = Field(default_factory=list)
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    extraction_backend: str = "rule_based"
    extracted_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class RelationsStatusData(BaseModel):
    mode: str
    cache_dir: str
    documents_count: int
    relation_count: int
    relation_types_count: dict[str, int] = Field(default_factory=dict)
    dependencies: list[str] = Field(default_factory=list)
    last_document: RelationDocumentSummary | None = None


class RelationsMockData(BaseModel):
    mode: str = "fallback"
    message: str = "relations module mock response"
    example: dict[str, Any] = Field(default_factory=dict)


class RelationsCollectionData(BaseModel):
    document_id: str
    count: int
    slice_count: int
    page_count: int
    relation_types_count: dict[str, int] = Field(default_factory=dict)
    by_slice: dict[str, int] = Field(default_factory=dict)
    by_page: dict[str, int] = Field(default_factory=dict)
    items: list[RelationItem] = Field(default_factory=list)

