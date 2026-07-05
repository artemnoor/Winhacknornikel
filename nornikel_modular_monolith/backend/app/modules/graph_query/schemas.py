from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class GraphQueryPreset(str, Enum):
    material_process_chain = "material_process_chain"
    conflict_areas = "conflict_areas"
    human_approved_paths = "human_approved_paths"
    document_knowledge_map = "document_knowledge_map"


class GraphQueryFilters(BaseModel):
    document_id: str | None = None
    node_type: list[str] = Field(default_factory=list)
    edge_type: list[str] = Field(default_factory=list)
    status: list[str] = Field(default_factory=list)
    min_confidence: float | None = None
    include_conflicts: bool = False
    include_rejected: bool = False
    only_human_approved: bool = False

    @field_validator("document_id", mode="before")
    @classmethod
    def _strip_document_id(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class GraphQueryRequest(BaseModel):
    query_type: str = "preset"
    preset: GraphQueryPreset | str | None = None
    document_id: str | None = None
    node_id: str | None = None
    source_node_id: str | None = None
    target_node_id: str | None = None
    graph_data: dict[str, Any] | None = None
    filters: GraphQueryFilters = Field(default_factory=GraphQueryFilters)
    limit: int = 25
    max_depth: int = 4
    all_simple_paths_limit: int = 10

    @field_validator("query_type", "document_id", "node_id", "source_node_id", "target_node_id", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class GraphNeighborsRequest(GraphQueryRequest):
    node_id: str


class GraphPathRequest(GraphQueryRequest):
    source_node_id: str
    target_node_id: str


class GraphSubgraphRequest(GraphQueryRequest):
    pass


class GraphExplainRequest(GraphQueryRequest):
    pass


class GraphQueryResult(BaseModel):
    query_type: str
    preset: str | None = None
    document_id: str | None = None
    node_id: str | None = None
    source_node_id: str | None = None
    target_node_id: str | None = None
    nodes: list[dict[str, Any]] = Field(default_factory=list)
    edges: list[dict[str, Any]] = Field(default_factory=list)
    nodes_count: int = 0
    edges_count: int = 0
    matched_nodes: list[dict[str, Any]] = Field(default_factory=list)
    matched_edges: list[dict[str, Any]] = Field(default_factory=list)
    shortest_path: list[str] = Field(default_factory=list)
    all_simple_paths: list[list[str]] = Field(default_factory=list)
    neighbors: list[dict[str, Any]] = Field(default_factory=list)
    applied_filters: dict[str, Any] = Field(default_factory=dict)
    evidence_texts: list[str] = Field(default_factory=list)
    provenance: list[dict[str, Any]] = Field(default_factory=list)
    why_this_result: str = ""
    explain: dict[str, Any] = Field(default_factory=dict)
