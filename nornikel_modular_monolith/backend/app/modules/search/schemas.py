from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class SearchResultType(str, Enum):
    document = "document"
    page = "page"
    block = "block"
    slice = "slice"
    entity = "entity"
    relation = "relation"
    claim = "claim"
    fact = "fact"


class SearchItemInput(BaseModel):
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


class SearchIndexRequest(BaseModel):
    documents: list[SearchItemInput] = Field(default_factory=list)
    pages: list[SearchItemInput] = Field(default_factory=list)
    blocks: list[SearchItemInput] = Field(default_factory=list)
    slices: list[SearchItemInput] = Field(default_factory=list)
    entities: list[SearchItemInput] = Field(default_factory=list)
    relations: list[SearchItemInput] = Field(default_factory=list)
    claims: list[SearchItemInput] = Field(default_factory=list)
    facts: list[SearchItemInput] = Field(default_factory=list)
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


class SearchFilters(BaseModel):
    document_id: str | None = None
    result_type: list[str] = Field(default_factory=list)
    entity_type: list[str] = Field(default_factory=list)
    status: list[str] = Field(default_factory=list)
    source: list[str] = Field(default_factory=list)
    date_from: str | None = None
    date_to: str | None = None
    min_score: float | None = None

    @field_validator("document_id", "date_from", "date_to", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class SearchQueryRequest(BaseModel):
    query: str
    filters: SearchFilters = Field(default_factory=SearchFilters)
    limit: int = 25
    offset: int = 0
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


class SearchResultItem(BaseModel):
    result_id: str
    result_type: str
    title: str
    snippet: str
    score: float
    source_document_id: str | None = None
    page: int | None = None
    slice_id: str | None = None
    matched_text: str | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)
    entity_type: str | None = None
    status: str | None = None
    source: str | None = None
    date: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class SearchDocumentRecord(BaseModel):
    document_id: str
    indexed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    results_count: int = 0
    by_result_type: dict[str, int] = Field(default_factory=dict)
    by_status: dict[str, int] = Field(default_factory=dict)
    results: list[SearchItemInput] = Field(default_factory=list)
    source_metadata: dict[str, Any] = Field(default_factory=dict)


class SearchDocumentView(BaseModel):
    document_id: str
    indexed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    results_count: int = 0
    by_result_type: dict[str, int] = Field(default_factory=dict)
    by_status: dict[str, int] = Field(default_factory=dict)
    results: list[SearchResultItem] = Field(default_factory=list)


class SearchStatsData(BaseModel):
    mode: str
    backend: str
    cache_dir: str
    documents_count: int
    results_count: int
    by_result_type: dict[str, int] = Field(default_factory=dict)
    by_status: dict[str, int] = Field(default_factory=dict)
    by_source: dict[str, int] = Field(default_factory=dict)
    indexed_terms_count: int = 0
    dependencies: list[str] = Field(default_factory=list)
    last_document: SearchDocumentView | None = None


class SearchMockData(BaseModel):
    mode: str = "fallback"
    message: str = "search module mock response"
    example: dict[str, Any] = Field(default_factory=dict)
