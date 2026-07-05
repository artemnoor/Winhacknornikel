from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class GraphExportFormat(str, Enum):
    json = "json"
    graphml = "graphml"
    cytoscape = "cytoscape"


class GraphNodeType(str, Enum):
    entity = "entity"
    relation = "relation"
    confidence_result = "confidence_result"
    validation_result = "validation_result"
    contradiction = "contradiction"
    expert_review = "expert_review"
    fact_version = "fact_version"
    fact = "fact"


class GraphEdgeType(str, Enum):
    uses_material = "uses_material"
    operates_at_condition = "operates_at_condition"
    produces_output = "produces_output"
    described_in = "described_in"
    validated_by = "validated_by"
    has_parameter = "has_parameter"
    has_property = "has_property"
    performed_at = "performed_at"
    authored_by = "authored_by"
    confidence_for = "confidence_for"
    validation_for = "validation_for"
    conflicts_with = "conflicts_with"
    review_of = "review_of"
    resolves = "resolves"
    selects_version = "selects_version"
    version_of = "version_of"
    supersedes = "supersedes"
    relation_source = "relation_source"
    relation_target = "relation_target"


class GraphEntityInput(BaseModel):
    entity_id: str
    entity_type: str
    status: str = "candidate"
    raw_text: str | None = None
    normalized_text: str | None = None
    canonical_id: str | None = None
    confidence: float = 0.0
    confidence_reason: str | None = None
    extraction_method: str | None = None
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    text_span: str | None = None
    start_char: int | None = None
    end_char: int | None = None
    source_text: str | None = None
    language: str | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)

    @field_validator("entity_id", "entity_type", "status", "raw_text", "normalized_text", "canonical_id", "confidence_reason", "extraction_method", "source_document_id", "slice_id", "text_span", "source_text", "language", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class GraphRelationInput(BaseModel):
    relation_id: str
    relation_type: str
    status: str = "candidate"
    source_entity_id: str
    target_entity_id: str
    source_entity: GraphEntityInput
    target_entity: GraphEntityInput
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    evidence_text: str | None = None
    text_span: str | None = None
    confidence: float = 0.0
    confidence_reason: str | None = None
    extraction_method: str | None = None
    matched_rule: str | None = None
    matched_trigger: str | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)

    @field_validator("relation_id", "relation_type", "status", "source_entity_id", "target_entity_id", "source_document_id", "slice_id", "evidence_text", "text_span", "confidence_reason", "extraction_method", "matched_rule", "matched_trigger", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class GraphConfidenceInput(BaseModel):
    item_type: str
    item_id: str
    entity_id: str | None = None
    relation_id: str | None = None
    confidence: float = 0.0
    confidence_level: str | None = None
    confidence_reason: str | None = None
    score_breakdown: dict[str, Any] = Field(default_factory=dict)
    status: str | None = None
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    canonical_id: str | None = None
    extraction_method: str | None = None
    raw_text: str | None = None
    normalized_text: str | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)

    @field_validator("item_type", "item_id", "entity_id", "relation_id", "confidence_level", "confidence_reason", "status", "source_document_id", "slice_id", "canonical_id", "extraction_method", "raw_text", "normalized_text", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class GraphValidationInput(BaseModel):
    validation_id: str
    item_type: str
    item_id: str
    validation_status: str
    validation_reason: str | None = None
    required_review: bool = True
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    confidence: float | None = None
    confidence_level: str | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)

    @field_validator("validation_id", "item_type", "item_id", "validation_status", "validation_reason", "source_document_id", "slice_id", "confidence_level", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class GraphContradictionInput(BaseModel):
    contradiction_id: str
    contradiction_type: str
    status: str = "conflict_candidate"
    severity: str = "medium"
    confidence: float = 0.0
    conflict_reason: str | None = None
    required_review: bool = True
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    conflicting_item_ids: list[str] = Field(default_factory=list)
    evidence_texts: list[str] = Field(default_factory=list)
    resolution: dict[str, Any] = Field(default_factory=dict)
    provenance: dict[str, Any] = Field(default_factory=dict)

    @field_validator("contradiction_id", "contradiction_type", "status", "severity", "conflict_reason", "source_document_id", "slice_id", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class GraphExpertReviewInput(BaseModel):
    review_id: str = Field(default_factory=lambda: f"review-{uuid4().hex}")
    reviewer_id: str
    reviewer_role: str
    target_id: str
    target_type: str
    action: str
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
    provenance: dict[str, Any] = Field(default_factory=dict)

    @field_validator("review_id", "reviewer_id", "reviewer_role", "target_id", "target_type", "action", "comment", "previous_status", "new_status", "document_id", "selected_fact_version_id", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class GraphFactVersionInput(BaseModel):
    fact_id: str
    fact_type: str
    version_id: str
    version_number: int = 1
    version_status: str = "active"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    created_by: str | None = None
    change_type: str | None = None
    previous_version_id: str | None = None
    source_module: str | None = None
    change_reason: str | None = None
    snapshot: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    provenance: dict[str, Any] = Field(default_factory=dict)

    @field_validator("fact_id", "fact_type", "version_id", "version_status", "created_by", "change_type", "previous_version_id", "source_module", "change_reason", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class GraphBuildRequest(BaseModel):
    document_id: str | None = None
    entities: list[GraphEntityInput] = Field(default_factory=list)
    relations: list[GraphRelationInput] = Field(default_factory=list)
    confidence_results: list[GraphConfidenceInput] = Field(default_factory=list)
    validation_results: list[GraphValidationInput] = Field(default_factory=list)
    contradictions: list[GraphContradictionInput] = Field(default_factory=list)
    expert_review_results: list[GraphExpertReviewInput] = Field(default_factory=list)
    fact_versions: list[GraphFactVersionInput] = Field(default_factory=list)
    fallback_to_mock: bool = True
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("document_id", mode="before")
    @classmethod
    def _strip_document_id(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class GraphUpsertRequest(GraphBuildRequest):
    pass


class GraphExportRequest(BaseModel):
    document_id: str
    format: GraphExportFormat = GraphExportFormat.json
    fallback_to_mock: bool = True
    include_metadata: bool = True

    @field_validator("document_id", mode="before")
    @classmethod
    def _strip_document_id(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


BuildGraphRequest = GraphBuildRequest
UpsertGraphRequest = GraphUpsertRequest
ExportGraphRequest = GraphExportRequest


class GraphNodeRecord(BaseModel):
    node_id: str
    node_type: GraphNodeType | str
    label: str
    canonical_id: str | None = None
    source_document_id: str | None = None
    confidence: float = 0.0
    status: str = "candidate"
    provenance: dict[str, Any] = Field(default_factory=dict)
    payload: dict[str, Any] = Field(default_factory=dict)


class GraphEdgeRecord(BaseModel):
    edge_id: str
    edge_type: GraphEdgeType | str
    source_node_id: str
    target_node_id: str
    confidence: float = 0.0
    status: str = "candidate"
    evidence_text: str | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("edge_id", "evidence_text", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class GraphDocumentSummary(BaseModel):
    document_id: str
    nodes_count: int = 0
    edges_count: int = 0
    by_node_type: dict[str, int] = Field(default_factory=dict)
    by_edge_type: dict[str, int] = Field(default_factory=dict)
    by_status: dict[str, int] = Field(default_factory=dict)
    conflicts_count: int = 0
    human_approved_count: int = 0
    reviewed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class GraphDocumentRecord(BaseModel):
    document_id: str
    nodes_count: int = 0
    edges_count: int = 0
    by_node_type: dict[str, int] = Field(default_factory=dict)
    by_edge_type: dict[str, int] = Field(default_factory=dict)
    by_status: dict[str, int] = Field(default_factory=dict)
    conflicts_count: int = 0
    human_approved_count: int = 0
    nodes: list[GraphNodeRecord] = Field(default_factory=list)
    edges: list[GraphEdgeRecord] = Field(default_factory=list)
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    built_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class GraphStatsData(BaseModel):
    mode: str
    cache_dir: str
    documents_count: int
    nodes_count: int
    edges_count: int
    by_node_type: dict[str, int] = Field(default_factory=dict)
    by_edge_type: dict[str, int] = Field(default_factory=dict)
    by_status: dict[str, int] = Field(default_factory=dict)
    conflicts_count: int = 0
    human_approved_count: int = 0
    dependencies: list[str] = Field(default_factory=list)
    last_document: GraphDocumentSummary | None = None


class GraphMockData(BaseModel):
    mode: str = "fallback"
    message: str = "graph module mock response"
    example: dict[str, Any] = Field(default_factory=dict)
