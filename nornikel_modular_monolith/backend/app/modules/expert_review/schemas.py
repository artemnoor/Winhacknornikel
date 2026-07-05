from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class ReviewAction(str, Enum):
    approve = "approve"
    reject = "reject"
    request_changes = "request_changes"
    mark_as_disputed = "mark_as_disputed"
    resolve_contradiction = "resolve_contradiction"
    add_comment = "add_comment"


class ReviewTargetType(str, Enum):
    entity = "entity"
    relation = "relation"
    validation_result = "validation_result"
    confidence_result = "confidence_result"
    contradiction = "contradiction"
    fact_version = "fact_version"
    claim = "claim"


class ReviewContextEntityInput(BaseModel):
    entity_id: str
    entity_type: str
    status: str | None = None
    raw_text: str | None = None
    normalized_text: str | None = None
    canonical_id: str | None = None
    confidence: float | None = None
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    text_span: str | None = None
    start_char: int | None = None
    end_char: int | None = None

    @field_validator("entity_id", "entity_type", "status", "raw_text", "normalized_text", "canonical_id", "source_document_id", "slice_id", "text_span", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class ReviewContextRelationInput(BaseModel):
    relation_id: str
    relation_type: str
    status: str | None = None
    source_entity_id: str
    target_entity_id: str
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    evidence_text: str | None = None
    text_span: str | None = None
    confidence: float | None = None

    @field_validator("relation_id", "relation_type", "status", "source_document_id", "slice_id", "evidence_text", "text_span", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class ReviewContextValidationInput(BaseModel):
    validation_id: str
    item_type: str
    item_id: str
    validation_status: str
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None


class ReviewContextConfidenceInput(BaseModel):
    item_type: str
    item_id: str
    entity_id: str | None = None
    relation_id: str | None = None
    confidence: float = 0.0
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    canonical_id: str | None = None
    raw_text: str | None = None
    normalized_text: str | None = None


class ReviewContextContradictionInput(BaseModel):
    contradiction_id: str
    contradiction_type: str
    status: str
    severity: str
    confidence: float = 0.0
    conflict_reason: str | None = None
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    conflicting_item_ids: list[str] = Field(default_factory=list)
    evidence_texts: list[str] = Field(default_factory=list)


class ReviewContextFactVersionInput(BaseModel):
    fact_id: str
    fact_type: str
    version_id: str
    version_number: int = 1
    version_status: str = "active"
    created_by: str | None = None
    source_module: str | None = None
    change_type: str | None = None
    change_reason: str | None = None
    previous_version_id: str | None = None
    snapshot: dict[str, Any] = Field(default_factory=dict)

    @field_validator("fact_id", "fact_type", "version_id", "version_status", "created_by", "source_module", "change_type", "change_reason", "previous_version_id", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class ExpertReviewRequest(BaseModel):
    document_id: str | None = None
    target_type: ReviewTargetType
    target_id: str
    reviewer_id: str
    reviewer_role: str
    action: ReviewAction = ReviewAction.add_comment
    comment: str | None = None
    previous_status: str | None = None
    entities: list[ReviewContextEntityInput] = Field(default_factory=list)
    relations: list[ReviewContextRelationInput] = Field(default_factory=list)
    validation_results: list[ReviewContextValidationInput] = Field(default_factory=list)
    confidence_results: list[ReviewContextConfidenceInput] = Field(default_factory=list)
    contradictions: list[ReviewContextContradictionInput] = Field(default_factory=list)
    fact_versions: list[ReviewContextFactVersionInput] = Field(default_factory=list)
    selected_fact_version_id: str | None = None
    conflict_item_ids: list[str] = Field(default_factory=list)
    resolution_decision: str | None = None
    fallback_to_mock: bool = True
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("document_id", "target_id", "reviewer_id", "reviewer_role", "comment", "previous_status", "selected_fact_version_id", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class ReviewRecord(BaseModel):
    review_id: str = Field(default_factory=lambda: f"review-{uuid4().hex}")
    reviewer_id: str
    reviewer_role: str
    target_id: str
    target_type: ReviewTargetType
    action: ReviewAction
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    comment: str | None = None
    previous_status: str | None = None
    new_status: str
    human_approved: bool = False
    document_id: str | None = None
    target_snapshot: dict[str, Any] = Field(default_factory=dict)
    conflict_item_ids: list[str] = Field(default_factory=list)
    evidence_texts: list[str] = Field(default_factory=list)
    selected_fact_version_id: str | None = None
    selected_fact_version_snapshot: dict[str, Any] = Field(default_factory=dict)
    resolution: dict[str, Any] = Field(default_factory=dict)
    status_changed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source_context: dict[str, Any] = Field(default_factory=dict)


class ExpertReviewDocumentSummary(BaseModel):
    document_id: str
    review_count: int = 0
    pending_count: int = 0
    status_counts: dict[str, int] = Field(default_factory=dict)
    target_type_counts: dict[str, int] = Field(default_factory=dict)
    reviewer_counts: dict[str, int] = Field(default_factory=dict)
    last_review: ReviewRecord | None = None
    reviewed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ExpertReviewStatusData(BaseModel):
    mode: str
    cache_dir: str
    reviews_count: int
    pending_count: int
    status_counts: dict[str, int] = Field(default_factory=dict)
    dependencies: list[str] = Field(default_factory=list)
    last_document: ExpertReviewDocumentSummary | None = None


class ExpertReviewMockData(BaseModel):
    mode: str = "fallback"
    message: str = "expert_review module mock response"
    example: dict[str, Any] = Field(default_factory=dict)
