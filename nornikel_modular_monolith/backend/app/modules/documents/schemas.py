from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class DocumentLifecycleStatus(str, Enum):
    uploaded = "uploaded"
    ready = "ready"
    missing = "missing"
    failed = "failed"


class DocumentOptions(BaseModel):
    persist_content: bool = True
    persist_metadata: bool = True
    fallback_to_mock: bool = True
    normalize_filename: bool = True
    tags: list[str] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)


class DocumentCreateRequest(BaseModel):
    filename: str = Field(min_length=1)
    request_id: str | None = None
    content_type: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    options: DocumentOptions = Field(default_factory=DocumentOptions)

    @field_validator("filename")
    @classmethod
    def _strip_filename(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("filename is required")
        return value


class DocumentRunRequest(BaseModel):
    document_id: str | None = None
    filename: str | None = None
    content_base64: str | None = None
    request_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    options: DocumentOptions = Field(default_factory=DocumentOptions)


class DocumentRecord(BaseModel):
    document_id: str = Field(default_factory=lambda: str(uuid4()))
    filename: str
    content_type: str | None = None
    size_bytes: int = 0
    checksum_sha256: str
    status: DocumentLifecycleStatus = DocumentLifecycleStatus.uploaded
    request_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DocumentListItem(BaseModel):
    document_id: str
    filename: str
    status: DocumentLifecycleStatus
    size_bytes: int
    created_at: datetime
    updated_at: datetime


class DocumentStatusData(BaseModel):
    document_id: str
    status: DocumentLifecycleStatus
    filename: str
    size_bytes: int
    checksum_sha256: str
    request_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class DocumentsStatusData(BaseModel):
    mode: str
    storage_dir: str
    documents_count: int
    dependencies: list[str] = Field(default_factory=list)
    last_document: DocumentListItem | None = None


class DocumentMockData(BaseModel):
    mode: str = "fallback"
    message: str = "documents module mock response"
    example: dict[str, Any] = Field(default_factory=dict)


class DocumentRunData(BaseModel):
    operation: str
    document: DocumentRecord | None = None
    mode: str

