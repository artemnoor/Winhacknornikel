from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class SlicerSourceKind(str, Enum):
    parser = "parser"
    ocr = "ocr"
    manual = "manual"
    cache = "cache"


class SlicerOptions(BaseModel):
    strategy: str = "rule_based"
    fallback_to_mock: bool = True
    use_mock_ai_fallback: bool = True
    preserve_tables_as_slices: bool = True
    merge_short_blocks: bool = True
    min_heading_score: float = 0.65
    max_blocks_per_slice: int = 12
    max_chars_per_slice: int = 2400
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("strategy")
    @classmethod
    def _normalize_strategy(cls, value: str) -> str:
        normalized = value.strip().lower()
        return normalized or "rule_based"


class SlicerBlockInput(BaseModel):
    block_id: str | None = None
    page_number: int | None = None
    kind: str = "text"
    text: str = ""
    bbox: list[float] | None = None
    source_backend: str = "parser"
    source_kind: SlicerSourceKind = SlicerSourceKind.parser
    order_index: int | None = None
    confidence: float | None = None
    heading_level: int | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("block_id", "text", "source_backend", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("kind")
    @classmethod
    def _normalize_kind(cls, value: str | None) -> str:
        if value is None:
            return "text"
        normalized = value.strip().lower()
        return normalized or "text"

    @field_validator("source_backend")
    @classmethod
    def _normalize_source_backend(cls, value: str | None) -> str:
        if value is None:
            return "parser"
        normalized = value.strip().lower()
        return normalized or "parser"


class SlicerRunRequest(BaseModel):
    document_id: str | None = None
    artifact_id: str | None = None
    source_path: str | None = None
    request_id: str | None = None
    options: SlicerOptions = Field(default_factory=SlicerOptions)
    pages: list[dict[str, Any]] = Field(default_factory=list)
    blocks: list[SlicerBlockInput] = Field(default_factory=list)
    ocr_blocks: list[SlicerBlockInput] = Field(default_factory=list)
    tables: list[dict[str, Any]] = Field(default_factory=list)
    images: list[dict[str, Any]] = Field(default_factory=list)
    slices: list[dict[str, Any]] = Field(default_factory=list)
    entities: list[dict[str, Any]] = Field(default_factory=list)
    relations: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("document_id", "artifact_id", "source_path")
    @classmethod
    def _strip_optional_ids(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        return value or None


class SlicerBlock(BaseModel):
    block_id: str
    page_number: int
    kind: str = "text"
    text: str = ""
    bbox: list[float] | None = None
    source_backend: str = "parser"
    source_kind: str = "parser"
    order_index: int = 0
    confidence: float | None = None
    heading_level: int | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class SlicerSlice(BaseModel):
    slice_id: str = Field(default_factory=lambda: f"slice-{uuid4().hex}")
    document_id: str
    slice_index: int
    title: str
    slice_type: str = "paragraph"
    page_start: int = 1
    page_end: int = 1
    block_ids: list[str] = Field(default_factory=list)
    blocks: list[dict[str, Any]] = Field(default_factory=list)
    text: str = ""
    confidence: float | None = None
    source_kinds: list[str] = Field(default_factory=list)
    source_backends: list[str] = Field(default_factory=list)
    # === Table-aware fields ===
    # When a slice represents a whole table (or contains one), we attach the
    # parsed rows here so the frontend can render it as a real <table> instead
    # of trying to parse "cell | cell | cell" text. Each row is a list of cells.
    table_data: dict[str, Any] | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SlicedDocumentRecord(BaseModel):
    document_id: str
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    request_id: str | None = None
    strategy: str = "rule_based"
    slicer_backend: str = "rule_based"
    page_count: int = 0
    block_count: int = 0
    slice_count: int = 0
    slices: list[SlicerSlice] = Field(default_factory=list)
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SlicerStatusData(BaseModel):
    mode: str
    cache_dir: str
    documents_count: int
    dependencies: list[str] = Field(default_factory=list)
    last_document: SlicedDocumentRecord | None = None


class SlicerMockData(BaseModel):
    mode: str = "fallback"
    message: str = "slicer module mock response"
    example: dict[str, Any] = Field(default_factory=dict)


class SlicerCollectionData(BaseModel):
    document_id: str
    count: int
    items: list[dict[str, Any]] = Field(default_factory=list)
