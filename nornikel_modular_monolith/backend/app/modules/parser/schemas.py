from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator


class ParserArtifactKind(str, Enum):
    path = "path"
    document_id = "document_id"
    artifact_id = "artifact_id"


class ParserOptions(BaseModel):
    extract_blocks: bool = True
    extract_tables: bool = True
    extract_images: bool = True
    fallback_to_mock: bool = True
    prefer_optional_backends: bool = True
    max_pages: int | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class ParserRunRequest(BaseModel):
    document_id: str | None = None
    artifact_id: str | None = None
    source_path: str | None = None
    filename: str | None = None
    request_id: str | None = None
    options: ParserOptions = Field(default_factory=ParserOptions)
    blocks: list[dict[str, Any]] = Field(default_factory=list)
    slices: list[dict[str, Any]] = Field(default_factory=list)
    entities: list[dict[str, Any]] = Field(default_factory=list)
    relations: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("document_id", "artifact_id", "filename")
    @classmethod
    def _strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        return value or None

    @field_validator("source_path")
    @classmethod
    def _normalize_source_path(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        return value or None


class ParserBlock(BaseModel):
    block_id: str
    page_number: int
    kind: str = "text"
    text: str = ""
    bbox: list[float] | None = None
    source_backend: str = "fallback"


class ParserTable(BaseModel):
    table_id: str
    page_number: int
    rows: list[list[str]] = Field(default_factory=list)
    bbox: list[float] | None = None
    source_backend: str = "fallback"


class ParserImage(BaseModel):
    image_id: str
    page_number: int
    name: str | None = None
    width: int | None = None
    height: int | None = None
    bbox: list[float] | None = None
    source_backend: str = "fallback"


class ParserPage(BaseModel):
    page_number: int
    text: str = ""
    text_length: int = 0
    block_count: int = 0
    table_count: int = 0
    image_count: int = 0
    block_ids: list[str] = Field(default_factory=list)
    table_ids: list[str] = Field(default_factory=list)
    image_ids: list[str] = Field(default_factory=list)
    width: float | None = None
    height: float | None = None


class ParserSourceInfo(BaseModel):
    document_id: str
    artifact_id: str | None = None
    source_kind: ParserArtifactKind
    source_path: str
    filename: str
    content_type: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ParsedDocumentRecord(BaseModel):
    document_id: str
    artifact_id: str | None = None
    source_kind: ParserArtifactKind
    source_path: str
    filename: str
    content_type: str | None = None
    parser_backend: str = "fallback"
    page_count: int = 0
    block_count: int = 0
    table_count: int = 0
    image_count: int = 0
    cache_paths: dict[str, str] = Field(default_factory=dict)
    result_ids: dict[str, str] = Field(default_factory=dict)
    timings: dict[str, float] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    request_id: str | None = None
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    parsed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ParserStatusData(BaseModel):
    mode: str
    cache_dir: str
    parsed_documents_count: int
    source_roots: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    last_document: ParsedDocumentRecord | None = None


class ParserMockData(BaseModel):
    mode: str = "fallback"
    message: str = "parser module mock response"
    example: dict[str, Any] = Field(default_factory=dict)


class ParserCollectionData(BaseModel):
    document_id: str
    count: int
    limit: int
    offset: int
    returned_count: int
    items: list[dict[str, Any]] = Field(default_factory=list)
