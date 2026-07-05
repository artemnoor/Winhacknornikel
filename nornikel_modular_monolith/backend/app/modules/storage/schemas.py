from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class StorageArtifactStatus(str, Enum):
    stored = "stored"
    missing = "missing"
    failed = "failed"


class StorageOptions(BaseModel):
    persist_content: bool = True
    persist_metadata: bool = True
    fallback_to_mock: bool = True
    normalize_filename: bool = True
    tags: list[str] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)


class StorageUploadRequest(BaseModel):
    filename: str = Field(min_length=1)
    document_id: str | None = None
    request_id: str | None = None
    content_type: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    options: StorageOptions = Field(default_factory=StorageOptions)

    @field_validator("filename")
    @classmethod
    def _strip_filename(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("filename is required")
        return value


class StorageRunRequest(BaseModel):
    artifact_id: str | None = None
    document_id: str | None = None
    filename: str | None = None
    content_base64: str | None = None
    request_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    options: StorageOptions = Field(default_factory=StorageOptions)
    blocks: list[dict[str, Any]] = Field(default_factory=list)
    slices: list[dict[str, Any]] = Field(default_factory=list)
    entities: list[dict[str, Any]] = Field(default_factory=list)
    relations: list[dict[str, Any]] = Field(default_factory=list)


class StorageArtifactRecord(BaseModel):
    artifact_id: str = Field(default_factory=lambda: str(uuid4()))
    filename: str
    document_id: str | None = None
    content_type: str | None = None
    size_bytes: int = 0
    checksum_sha256: str
    storage_uri: str
    status: StorageArtifactStatus = StorageArtifactStatus.stored
    request_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class StorageArtifactListItem(BaseModel):
    artifact_id: str
    filename: str
    document_id: str | None = None
    status: StorageArtifactStatus
    size_bytes: int
    storage_uri: str
    created_at: datetime
    updated_at: datetime


class StorageStatusData(BaseModel):
    mode: str
    storage_dir: str
    artifacts_count: int
    dependencies: list[str] = Field(default_factory=list)
    last_artifact: StorageArtifactListItem | None = None


class StorageMockData(BaseModel):
    mode: str = "fallback"
    message: str = "storage module mock response"
    example: dict[str, Any] = Field(default_factory=dict)


class StorageRunData(BaseModel):
    operation: str
    mode: str
    artifact: StorageArtifactRecord | None = None
    artifacts: list[StorageArtifactListItem] = Field(default_factory=list)

