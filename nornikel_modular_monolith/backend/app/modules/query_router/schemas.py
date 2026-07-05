from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class QueryRouteType(str, Enum):
    keyword_search = "keyword_search"
    semantic_search = "semantic_search"
    graph_query = "graph_query"
    path_query = "path_query"
    comparison_query = "comparison_query"
    numeric_filter_query = "numeric_filter_query"
    conflict_query = "conflict_query"
    expert_review_query = "expert_review_query"
    summary_query = "summary_query"


class QueryRouteRequest(BaseModel):
    query: str
    context: dict[str, Any] = Field(default_factory=dict)
    language: str = "auto"
    fallback_to_mock: bool = True
    allow_graph: bool = True
    allow_search: bool = True
    allow_semantic: bool = True
    allow_validation: bool = True
    allow_contradictions: bool = True
    allow_expert_review: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("query", "language", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class QueryRouteDecision(BaseModel):
    route: str
    query_type: QueryRouteType | str
    confidence: float
    reason: str
    suggested_payload: dict[str, Any] = Field(default_factory=dict)
    fallback_routes: list[str] = Field(default_factory=list)
    explanation: dict[str, Any] = Field(default_factory=dict)


class QueryRouterStatusData(BaseModel):
    mode: str
    cache_dir: str
    rules_version: str = "1.0.0"
    dependencies: list[str] = Field(default_factory=list)
    last_route: QueryRouteDecision | None = None
    routes_count: int = 0


class QueryRouterMockData(BaseModel):
    mode: str = "fallback"
    message: str = "query_router module mock response"
    example: dict[str, Any] = Field(default_factory=dict)
