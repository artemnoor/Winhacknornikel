from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class OcrSourceKind(str, Enum):
    path = "path"
    document_id = "document_id"
    artifact_id = "artifact_id"
    parser_page = "parser_page"
    page_input = "page_input"


class OcrOptions(BaseModel):
    preferred_backend: str = "auto"
    preprocess: bool = True
    fallback_to_mock: bool = True
    max_pages: int | None = None
    # === Optimization: skip pages where parser already extracted enough text ===
    # OCR is expensive. For "digital-born" PDFs (not scanned), parser (PyMuPDF)
    # already extracts the full text layer — running OCR on those pages is wasted work.
    # When `skip_text_pages=True`, OCR will consult the parser cache for the same
    # document_id and skip any page whose `text_length` >= `skip_text_min_chars`.
    skip_text_pages: bool = True
    skip_text_min_chars: int = 50
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("preferred_backend")
    @classmethod
    def _normalize_backend(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"paddle", "tesseract", "auto", "mock"}:
            return "auto"
        return normalized


class OcrPageInput(BaseModel):
    page_number: int | None = None
    image_path: str | None = None
    image_base64: str | None = None
    text_hint: str | None = None
    width: int | None = None
    height: int | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("image_path", "image_base64", "text_hint")
    @classmethod
    def _strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        return value or None


class OcrRunRequest(BaseModel):
    document_id: str | None = None
    artifact_id: str | None = None
    source_path: str | None = None
    request_id: str | None = None
    pages: list[OcrPageInput] = Field(default_factory=list)
    options: OcrOptions = Field(default_factory=OcrOptions)
    blocks: list[dict[str, Any]] = Field(default_factory=list)
    slices: list[dict[str, Any]] = Field(default_factory=list)
    entities: list[dict[str, Any]] = Field(default_factory=list)
    relations: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("document_id", "artifact_id", "source_path")
    @classmethod
    def _strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        return value or None


class OcrBlock(BaseModel):
    block_id: str
    page_number: int
    text: str
    bbox: list[float] | None = None
    confidence: float | None = None
    source_backend: str = "tesseract"
    word_count: int = 0


class OcrPageResult(BaseModel):
    page_number: int
    text: str
    blocks: list[OcrBlock] = Field(default_factory=list)
    confidence: float | None = None
    width: int | None = None
    height: int | None = None
    source_path: str | None = None
    source_kind: OcrSourceKind = OcrSourceKind.path


class OcrSourceInfo(BaseModel):
    document_id: str
    artifact_id: str | None = None
    source_kind: OcrSourceKind
    source_path: str
    filename: str
    content_type: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class OcrDocumentRecord(BaseModel):
    document_id: str
    artifact_id: str | None = None
    source_kind: OcrSourceKind
    source_path: str
    filename: str
    content_type: str | None = None
    ocr_backend: str = "mock"
    page_count: int = 0
    block_count: int = 0
    pages: list[OcrPageResult] = Field(default_factory=list)
    blocks: list[OcrBlock] = Field(default_factory=list)
    request_id: str | None = None
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    recognized_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class OcrStatusData(BaseModel):
    mode: str
    backend: str
    language: str
    ocr_version: str
    cache_dir: str
    documents_count: int
    source_roots: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    last_document: OcrDocumentRecord | None = None


class OcrMockData(BaseModel):
    mode: str = "fallback"
    message: str = "ocr module mock response"
    example: dict[str, Any] = Field(default_factory=dict)


class OcrCollectionData(BaseModel):
    document_id: str
    count: int
    items: list[dict[str, Any]] = Field(default_factory=list)
