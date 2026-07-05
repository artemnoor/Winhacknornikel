"""Schemas for rag_gap_checker module — v2 with structured candidates.

Key changes from v1:
  - CandidateStatus includes ambiguous_candidate
  - CandidateFact has relation_signature for dedup
  - CandidateFact has structured parameter fields (parameter_name, value, unit, raw_value)
  - CandidateFact has source_entity_type_hint and target_entity_type_hint
  - Ambiguous candidates have candidate_options list
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class CandidateType(str, Enum):
    entity = "entity"
    relation = "relation"
    claim = "claim"
    fact = "fact"


class CandidateStatus(str, Enum):
    candidate = "candidate"
    weak_candidate = "weak_candidate"
    ambiguous_candidate = "ambiguous_candidate"
    duplicate = "duplicate"  # already exists in graph or candidates


class MatchLevel(str, Enum):
    high = "high"
    medium = "medium"
    weak = "weak"


class GapCheckRequest(BaseModel):
    """Request to check for gaps between RAG results and graph."""
    query: str
    document_id: str
    rag_results: list[dict[str, Any]] = Field(default_factory=list)
    graph_nodes: list[dict[str, Any]] = Field(default_factory=list)
    graph_edges: list[dict[str, Any]] = Field(default_factory=list)
    existing_candidates: list[dict[str, Any]] = Field(default_factory=list)
    limit: int = 10
    fallback_to_mock: bool = True
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("query", "document_id")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()


class RelationOption(BaseModel):
    """One possible interpretation of an ambiguous relation."""
    relation_type: str
    source_entity_text: str
    source_entity_type_hint: str | None = None
    target_entity_text: str
    target_entity_type_hint: str | None = None


class CandidateFact(BaseModel):
    """A candidate fact/relation/entity proposed by the gap checker.

    NEVER has status green/verified/human_approved.
    All candidates flow: rag_gap_checker → confidence → validation → expert_review.
    """
    candidate_id: str = Field(default_factory=lambda: f"candidate-{uuid4().hex}")
    candidate_type: CandidateType
    status: CandidateStatus = CandidateStatus.candidate
    match_level: MatchLevel
    rag_score: float
    rag_text: str
    evidence_text: str
    source_document_id: str
    slice_id: str | None = None
    page: int | None = None

    # Entity fields
    entity_type: str | None = None
    entity_type_hint: str | None = None
    raw_text: str | None = None
    normalized_text: str | None = None

    # Relation fields
    relation_type: str | None = None
    source_entity_text: str | None = None
    source_entity_type_hint: str | None = None
    target_entity_text: str | None = None
    target_entity_type_hint: str | None = None

    # Structured parameter (for has_parameter / operates_at_condition)
    parameter_name: str | None = None
    parameter_value: float | None = None
    parameter_unit: str | None = None
    parameter_raw_value: str | None = None

    # Dedup signature: relation_type|normalized_source|normalized_target|value|unit|document_id
    relation_signature: str | None = None

    # For ambiguous candidates — multiple possible interpretations
    candidate_options: list[RelationOption] = Field(default_factory=list)

    # Metadata
    created_by: str = "rag_gap_checker"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict[str, Any] = Field(default_factory=dict)


class GapCheckResult(BaseModel):
    """Result of gap checking."""
    query: str
    document_id: str
    rag_results_count: int = 0
    graph_nodes_count: int = 0
    graph_edges_count: int = 0
    existing_candidates_count: int = 0
    gaps_detected: bool = False
    candidates_created: int = 0
    candidates: list[CandidateFact] = Field(default_factory=list)
    duplicates_skipped: int = 0
    weak_matches_skipped: int = 0
    ambiguous_created: int = 0
    requires_expert_review: bool = False
    top_score: float | None = None
    score_gap: float | None = None
    fallback_used: bool = False
    checked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class GapCheckStatusData(BaseModel):
    mode: str
    cache_dir: str
    candidates_count: int
    high_threshold: float
    medium_threshold: float
    weak_threshold: float
    dependencies: list[str] = Field(default_factory=list)
