"""LLM Entity Verifier — schemas."""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


class VerifierVerdict(str, Enum):
    correct = "correct"
    incorrect = "incorrect"
    partial = "partial"
    uncertain = "uncertain"


class VerifierAction(str, Enum):
    keep = "keep"
    drop = "drop"
    expand_span = "expand_span"
    change_type = "change_type"
    normalize = "normalize"
    merge_with_existing = "merge_with_existing"
    split_entity = "split_entity"
    needs_review = "needs_review"


class ContextLevel(str, Enum):
    window_1 = "window_1"      # 1 word left + entity + 1 word right
    window_5 = "window_5"      # 5 words left + entity + 5 words right
    sentence = "sentence"      # full sentence
    slice = "slice"            # full slice text


class EntityVerificationInput(BaseModel):
    document_id: str
    slice_id: str
    entity_id: str
    raw_text: str
    normalized_text: str = ""
    entity_type: str = "Unknown"
    confidence: float = 0.0
    validation_status: str = ""
    page: int = 1
    context_level: ContextLevel = ContextLevel.window_1
    left_context: str = ""
    right_context: str = ""
    full_sentence: str | None = None
    slice_text: str | None = None


class EntityVerificationResult(BaseModel):
    entity_id: str
    verdict: VerifierVerdict = VerifierVerdict.uncertain
    action: VerifierAction = VerifierAction.needs_review
    old_text: str = ""
    new_text: str | None = None
    old_entity_type: str = ""
    new_entity_type: str | None = None
    reason: str = ""
    confidence: float = 0.0
    needs_more_context: bool = False
    required_context_level: ContextLevel | None = None
    requires_expert_review: bool = True


class EntityVerificationAuditEntry(BaseModel):
    audit_id: str = Field(default_factory=lambda: f"audit-{uuid4().hex}")
    entity_id: str
    document_id: str
    slice_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    input_snapshot: dict[str, Any]
    result: EntityVerificationResult
    llm_used: bool = False
    cached: bool = False
    context_level_used: ContextLevel = ContextLevel.window_1


class EntityVerifierStats(BaseModel):
    enabled: bool = True
    selected_for_review: int = 0
    verified: int = 0
    kept: int = 0
    expanded_span: int = 0
    changed_type: int = 0
    dropped_as_noise: int = 0
    needs_review: int = 0
    llm_calls: int = 0
    context_expansions: int = 0
    fallback_used: bool = False
    cache_hits: int = 0


class EntityVerifierRequest(BaseModel):
    document_id: str | None = None
    entities: list[dict[str, Any]] = Field(default_factory=list)
    slices: list[dict[str, Any]] = Field(default_factory=list)
    confidence_results: list[dict[str, Any]] = Field(default_factory=list)
    validation_results: list[dict[str, Any]] = Field(default_factory=list)
    max_entities_to_verify: int = 50
    fallback_to_mock: bool = True


class EntityVerifierStatusData(BaseModel):
    mode: str
    cache_dir: str
    cache_entries: int
    llm_available: bool
    dependencies: list[str] = Field(default_factory=list)


class EntityVerifierMockData(BaseModel):
    mode: str = "fallback"
    message: str = "entity_verifier mock response"
    example: dict[str, Any] = Field(default_factory=dict)
