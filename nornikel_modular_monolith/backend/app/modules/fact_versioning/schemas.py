from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class FactVersionType(str, Enum):
    entity = "entity"
    relation = "relation"
    validation_result = "validation_result"
    confidence_result = "confidence_result"
    contradiction = "contradiction"
    claim = "claim"


class FactVersionStatus(str, Enum):
    active = "active"
    superseded = "superseded"
    archived = "archived"
    rejected = "rejected"


class FactVersionInput(BaseModel):
    fact_id: str
    fact_type: FactVersionType
    snapshot: dict[str, Any] = Field(default_factory=dict)
    created_by: str
    source_module: str
    change_type: str
    change_reason: str
    previous_version_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    fallback_to_mock: bool = True

    @field_validator("fact_id", "created_by", "source_module", "change_type", "change_reason", "previous_version_id", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class CreateVersionRequest(FactVersionInput):
    pass


class CompareVersionsRequest(BaseModel):
    left_version_id: str
    right_version_id: str

    @field_validator("left_version_id", "right_version_id", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class ArchiveVersionRequest(BaseModel):
    version_id: str
    archived_by: str
    archive_reason: str

    @field_validator("version_id", "archived_by", "archive_reason", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class RejectVersionRequest(BaseModel):
    version_id: str
    rejected_by: str
    reject_reason: str

    @field_validator("version_id", "rejected_by", "reject_reason", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class VersionFieldDiff(BaseModel):
    old_value: Any = None
    new_value: Any = None


class VersionDiff(BaseModel):
    changed_fields: dict[str, VersionFieldDiff] = Field(default_factory=dict)
    added_fields: dict[str, Any] = Field(default_factory=dict)
    removed_fields: dict[str, Any] = Field(default_factory=dict)
    change_summary: str = "no changes"


class FactVersionRecord(BaseModel):
    fact_id: str
    fact_type: FactVersionType
    version_id: str = Field(default_factory=lambda: f"version-{uuid4().hex}")
    version_number: int = 1
    version_status: FactVersionStatus = FactVersionStatus.active
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    created_by: str
    change_type: str
    previous_version_id: str | None = None
    source_module: str
    change_reason: str
    snapshot: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    status_changed_at: datetime | None = None
    status_changed_by: str | None = None
    status_change_reason: str | None = None


class FactVersionSummary(BaseModel):
    fact_id: str
    fact_type: FactVersionType
    version_count: int = 0
    active_version_id: str | None = None
    latest_version_id: str | None = None
    status_counts: dict[str, int] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class FactVersioningStatusData(BaseModel):
    mode: str
    cache_dir: str
    facts_count: int
    version_count: int
    status_counts: dict[str, int] = Field(default_factory=dict)
    dependencies: list[str] = Field(default_factory=list)
    last_fact: FactVersionSummary | None = None


class FactVersioningMockData(BaseModel):
    mode: str = "fallback"
    message: str = "fact_versioning module mock response"
    example: dict[str, Any] = Field(default_factory=dict)
