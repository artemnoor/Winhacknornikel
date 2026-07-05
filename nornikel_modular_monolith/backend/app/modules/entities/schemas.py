from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class EntityStatus(str, Enum):
    confirmed = "confirmed"
    candidate = "candidate"
    unknown = "unknown"


class EntityExtractionMethod(str, Enum):
    dictionary = "dictionary"
    rule = "rule"
    nlp = "nlp"
    normalized_term = "normalized_term"
    llm = "llm"
    llm_cross_slice = "llm_cross_slice"
    mock = "mock"


class EntitiesLanguageHint(str, Enum):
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


class EntitySliceInput(BaseModel):
    slice_id: str | None = None
    document_id: str | None = None
    page: int | None = None
    title: str | None = None
    text: str = ""
    blocks: list[dict[str, Any]] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("slice_id", "document_id", "title", mode="before")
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


class ExtractFromTextRequest(BaseModel):
    document_id: str | None = None
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    slice_id: str | None = None
    page: int = 1
    text: str
    normalized_terms: list[NormalizedTermInput] = Field(default_factory=list)
    language_hint: EntitiesLanguageHint = EntitiesLanguageHint.auto
    fallback_to_mock: bool = True
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("document_id", "artifact_id", "source_path", "filename", "slice_id", mode="before")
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


class ExtractFromSlicesRequest(BaseModel):
    document_id: str | None = None
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    normalized_terms: list[NormalizedTermInput] = Field(default_factory=list)
    slices: list[EntitySliceInput] = Field(default_factory=list)
    language_hint: EntitiesLanguageHint = EntitiesLanguageHint.auto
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
    def _require_slices(cls, value: list[EntitySliceInput]) -> list[EntitySliceInput]:
        if not value:
            raise ValueError("slices are required")
        return value


class EntitiesRunRequest(BaseModel):
    document_id: str | None = None
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    text: str | None = None
    slice_id: str | None = None
    page: int | None = None
    normalized_terms: list[NormalizedTermInput] = Field(default_factory=list)
    slices: list[EntitySliceInput] = Field(default_factory=list)
    language_hint: EntitiesLanguageHint = EntitiesLanguageHint.auto
    fallback_to_mock: bool = True
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("document_id", "artifact_id", "source_path", "filename", "slice_id", mode="before")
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
    def _strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        return value or None


class EntityItem(BaseModel):
    entity_id: str = Field(default_factory=lambda: f"entity-{uuid4().hex}")
    entity_type: str
    status: EntityStatus
    raw_text: str
    normalized_text: str
    canonical_id: str | None = None
    confidence: float
    confidence_reason: str
    extraction_method: EntityExtractionMethod
    source_document_id: str
    slice_id: str
    page: int
    text_span: str
    start_char: int
    end_char: int
    matched_rule: str | None = None
    matched_dictionary: str | None = None
    matched_alias: str | None = None
    aliases: list[str] = Field(default_factory=list)
    synonyms: list[str] = Field(default_factory=list)
    relation_keys: list[str] = Field(default_factory=list)
    source_text: str | None = None
    language: str | None = None


class EntitySliceRecord(BaseModel):
    document_id: str
    slice_id: str
    page: int
    count: int
    items: list[EntityItem] = Field(default_factory=list)
    title: str | None = None
    source_text: str | None = None
    extracted_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class EntityDocumentSummary(BaseModel):
    document_id: str
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    page_count: int = 0
    slice_count: int = 0
    entity_count: int = 0
    entity_types_count: dict[str, int] = Field(default_factory=dict)
    extracted_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class EntityDocumentRecord(BaseModel):
    document_id: str
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    request_id: str | None = None
    page_count: int = 0
    slice_count: int = 0
    entity_count: int = 0
    count: int = 0
    entity_types_count: dict[str, int] = Field(default_factory=dict)
    by_slice: dict[str, int] = Field(default_factory=dict)
    by_page: dict[str, int] = Field(default_factory=dict)
    items: list[EntityItem] = Field(default_factory=list)
    slice_summaries: list[dict[str, Any]] = Field(default_factory=list)
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    extraction_backend: str = "rule_based"
    extracted_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class EntitiesStatusData(BaseModel):
    mode: str
    cache_dir: str
    documents_count: int
    entity_count: int
    entity_types_count: dict[str, int] = Field(default_factory=dict)
    dependencies: list[str] = Field(default_factory=list)
    last_document: EntityDocumentSummary | None = None


class EntitiesMockData(BaseModel):
    mode: str = "fallback"
    message: str = "entities module mock response"
    example: dict[str, Any] = Field(default_factory=dict)


class EntitiesCollectionData(BaseModel):
    document_id: str
    count: int
    slice_count: int
    page_count: int
    entity_types_count: dict[str, int] = Field(default_factory=dict)
    by_slice: dict[str, int] = Field(default_factory=dict)
    by_page: dict[str, int] = Field(default_factory=dict)
    items: list[EntityItem] = Field(default_factory=list)
