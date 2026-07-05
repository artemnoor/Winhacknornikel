from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class SemanticSearchBackend(str, Enum):
    auto = "auto"
    sentence_transformers = "sentence-transformers"
    lexical = "lexical"
    mock = "mock"


class SemanticSearchItemInput(BaseModel):
    result_id: str
    result_type: str
    title: str | None = None
    text: str | None = None
    matched_text: str | None = None
    source_document_id: str | None = None
    page: int | None = None
    slice_id: str | None = None
    status: str | None = None
    entity_type: str | None = None
    relation_type: str | None = None
    source: str | None = None
    date: str | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator(
        "result_id",
        "result_type",
        "title",
        "text",
        "matched_text",
        "source_document_id",
        "slice_id",
        "status",
        "entity_type",
        "relation_type",
        "source",
        "date",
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


class SemanticSearchIndexRequest(BaseModel):
    documents: list[SemanticSearchItemInput] = Field(default_factory=list)
    pages: list[SemanticSearchItemInput] = Field(default_factory=list)
    blocks: list[SemanticSearchItemInput] = Field(default_factory=list)
    slices: list[SemanticSearchItemInput] = Field(default_factory=list)
    entities: list[SemanticSearchItemInput] = Field(default_factory=list)
    relations: list[SemanticSearchItemInput] = Field(default_factory=list)
    claims: list[SemanticSearchItemInput] = Field(default_factory=list)
    facts: list[SemanticSearchItemInput] = Field(default_factory=list)
    fallback_to_mock: bool = True
    source_document_id: str | None = None
    indexed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("source_document_id", mode="before")
    @classmethod
    def _strip_source_document_id(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class SemanticSearchFilters(BaseModel):
    document_id: str | None = None
    result_type: list[str] = Field(default_factory=list)
    entity_type: list[str] = Field(default_factory=list)
    status: list[str] = Field(default_factory=list)
    min_score: float | None = None
    top_k: int | None = None

    @field_validator("document_id", mode="before")
    @classmethod
    def _strip_document_id(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class SemanticSearchQueryRequest(BaseModel):
    query: str
    filters: SemanticSearchFilters = Field(default_factory=SemanticSearchFilters)
    top_k: int = 10
    fallback_to_mock: bool = True

    @field_validator("query", mode="before")
    @classmethod
    def _strip_query(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class SemanticSearchSimilarRequest(BaseModel):
    source_result_id: str | None = None
    source_text: str | None = None
    document_id: str | None = None
    filters: SemanticSearchFilters = Field(default_factory=SemanticSearchFilters)
    top_k: int = 10
    fallback_to_mock: bool = True

    @field_validator("source_result_id", "source_text", "document_id", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class SemanticSearchResultItem(BaseModel):
    result_id: str
    result_type: str
    semantic_score: float
    title: str
    snippet: str
    source_document_id: str | None = None
    page: int | None = None
    slice_id: str | None = None
    matched_text: str | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)
    explanation: str = ""
    entity_type: str | None = None
    status: str | None = None
    source: str | None = None
    date: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class SemanticSearchDocumentRecord(BaseModel):
    document_id: str
    indexed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    results_count: int = 0
    by_result_type: dict[str, int] = Field(default_factory=dict)
    by_status: dict[str, int] = Field(default_factory=dict)
    results: list[SemanticSearchItemInput] = Field(default_factory=list)
    vectors: dict[str, list[float]] = Field(default_factory=dict)
    source_metadata: dict[str, Any] = Field(default_factory=dict)


class SemanticSearchDocumentView(BaseModel):
    document_id: str
    indexed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    results_count: int = 0
    by_result_type: dict[str, int] = Field(default_factory=dict)
    by_status: dict[str, int] = Field(default_factory=dict)
    results: list[SemanticSearchResultItem] = Field(default_factory=list)


class SemanticSearchStatsData(BaseModel):
    mode: str
    backend: str
    model_name: str | None = None
    cache_dir: str
    documents_count: int
    results_count: int
    indexed_vectors_count: int
    embedding_cache_count: int
    by_result_type: dict[str, int] = Field(default_factory=dict)
    by_status: dict[str, int] = Field(default_factory=dict)
    dependencies: list[str] = Field(default_factory=list)
    last_document: SemanticSearchDocumentView | None = None


class SemanticSearchMockData(BaseModel):
    mode: str = "fallback"
    message: str = "semantic_search module mock response"
    example: dict[str, Any] = Field(default_factory=dict)
