from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

from .adapters import contains_any, contains_phrase, normalize_text, tokenize_text, unique
from .config import QueryRouterSettings
from .repository import QueryRouterRepository
from .response import ModuleResponse, build_response
from .schemas import (
    QueryRouteDecision,
    QueryRouteRequest,
    QueryRouteType,
    QueryRouterMockData,
    QueryRouterStatusData,
)


PATH_KEYWORDS = {
    "path",
    "paths",
    "route",
    "neighbor",
    "neighbors",
    "neighbour",
    "neighbours",
    "shortest",
    "between",
    "chain",
    "цепочка",
    "путь",
    "маршрут",
    "сосед",
    "соседи",
}

CONFLICT_KEYWORDS = {
    "conflict",
    "conflicting",
    "contradiction",
    "contradict",
    "disputed",
    "dispute",
    "inconsistency",
    "inconsistent",
    "спор",
    "спорный",
    "конфликт",
    "противореч",
}

EXPERT_KEYWORDS = {
    "review",
    "approve",
    "approved",
    "reject",
    "rejected",
    "expert",
    "lead expert",
    "human",
    "human approved",
    "mark as disputed",
    "needs review",
    "change request",
    "request changes",
    "эксперт",
    "одобр",
    "отклон",
}

COMPARISON_KEYWORDS = {
    "compare",
    "comparison",
    "versus",
    "vs",
    "difference",
    "different",
    "better",
    "worse",
    "contrast",
    "сравни",
    "сравнение",
    "разница",
}

SUMMARY_KEYWORDS = {
    "summary",
    "summarize",
    "summarise",
    "overview",
    "brief",
    "summarize the document",
    "give me a summary",
    "explain the document",
    "резюме",
    "сводка",
    "кратко",
    "обзор",
}

NUMERIC_KEYWORDS = {
    "%",
    "mg",
    "g",
    "kg",
    "ppm",
    "pH",
    "ph",
    "temperature",
    "pressure",
    "rate",
    "ratio",
    "min",
    "max",
    "range",
    "выше",
    "ниже",
    "больше",
    "меньше",
    "процент",
    "ppm",
}


@dataclass(frozen=True)
class _Decision:
    route: str
    query_type: QueryRouteType
    confidence: float
    reason: str
    suggested_payload: dict[str, Any]
    fallback_routes: list[str]
    explanation: dict[str, Any]


class QueryRouterService:
    def __init__(self, repository: QueryRouterRepository, settings: QueryRouterSettings | None = None) -> None:
        self.repository = repository
        self.settings = settings or QueryRouterSettings()

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "module": self.settings.module_name,
                "healthy": True,
                "mode": "real" if self.settings.use_real_query_router else "mock",
            },
        )

    def status(self) -> ModuleResponse:
        last_route = self.repository.last_route()
        return build_response(
            status="ok",
            version=self.settings.version,
            data=QueryRouterStatusData(
                mode="real" if self.settings.use_real_query_router else "mock",
                cache_dir=str(self.settings.cache_dir),
                dependencies=["fastapi", "pydantic", "pytest"],
                last_route=last_route,
                routes_count=self.repository.count(),
            ).model_dump(mode="json"),
        )

    def mock(self) -> ModuleResponse:
        return build_response(
            status="mock",
            version=self.settings.version,
            data=QueryRouterMockData(
                example={
                    "query": "compare nickel and copper recovery",
                    "route": "search",
                    "query_type": "comparison_query",
                }
            ).model_dump(mode="json"),
        )

    def run_query(self, payload: QueryRouteRequest | None = None, **kwargs: Any) -> ModuleResponse:
        return self.route(payload, **kwargs)

    def route(self, payload: QueryRouteRequest | None = None, **kwargs: Any) -> ModuleResponse:
        request = payload or QueryRouteRequest(**kwargs)
        if not self.settings.use_real_query_router and request.fallback_to_mock:
            return self.mock()
        decision = self._classify(request)
        self.repository.save_route(
            QueryRouteDecision(
                route=decision.route,
                query_type=decision.query_type,
                confidence=decision.confidence,
                reason=decision.reason,
                suggested_payload=decision.suggested_payload,
                fallback_routes=decision.fallback_routes,
                explanation=decision.explanation,
            )
        )
        return build_response(
            status="real",
            version=self.settings.version,
            data={
                "route": decision.route,
                "query_type": decision.query_type.value,
                "confidence": decision.confidence,
                "reason": decision.reason,
                "suggested_payload": decision.suggested_payload,
                "fallback_routes": decision.fallback_routes,
                "explanation": decision.explanation,
            },
            confidence=decision.confidence,
        )

    def _classify(self, request: QueryRouteRequest) -> _Decision:
        text = normalize_text(request.query)
        tokens = tokenize_text(text)
        lower = text.lower()
        features = {
            "path": contains_any(tokens, PATH_KEYWORDS) or contains_phrase(lower, ["shortest path", "path from", "path to", "route from", "route to"]),
            "conflict": contains_any(tokens, CONFLICT_KEYWORDS),
            "expert": contains_any(tokens, EXPERT_KEYWORDS),
            "comparison": contains_any(tokens, COMPARISON_KEYWORDS),
            "summary": contains_any(tokens, SUMMARY_KEYWORDS),
            "numeric": self._looks_numeric(text, tokens),
        }
        if features["conflict"]:
            return self._decision(
                route=self._pick_route(request, ["graph_query", "validation", "contradictions"]),
                query_type=QueryRouteType.conflict_query,
                confidence=0.96,
                reason="Detected dispute, contradiction or conflict keywords.",
                query_text=text,
                features=features,
                suggested_payload={
                    "query": text,
                    "filters": {"include_conflicts": True, "include_rejected": False},
                    "query_type": "conflict_query",
                },
                fallback_routes=["validation", "contradictions", "graph_query", "semantic_search"],
            )
        if features["path"] and features["expert"]:
            return self._decision(
                route=self._pick_route(request, ["graph_query", "graph", "validation"]),
                query_type=QueryRouteType.graph_query,
                confidence=0.9,
                reason="Detected a graph traversal request with human approval constraints.",
                query_text=text,
                features=features,
                suggested_payload={
                    "query_type": "subgraph",
                    "filters": {"only_human_approved": True, "include_conflicts": False},
                },
                fallback_routes=["graph_query", "validation", "search"],
            )
        if features["path"]:
            return self._decision(
                route=self._pick_route(request, ["graph_query", "graph"]),
                query_type=QueryRouteType.path_query,
                confidence=0.91,
                reason="Detected graph traversal or path language.",
                query_text=text,
                features=features,
                suggested_payload={
                    "query_type": "path",
                    "source_node_id": None,
                    "target_node_id": None,
                    "filters": {"include_conflicts": True, "include_rejected": True},
                },
                fallback_routes=["graph_query", "graph", "search"],
            )
        if features["expert"]:
            return self._decision(
                route=self._pick_route(request, ["validation", "expert_review", "graph_query"]),
                query_type=QueryRouteType.expert_review_query,
                confidence=0.93,
                reason="Detected reviewer or approval workflow language.",
                query_text=text,
                features=features,
                suggested_payload={
                    "query": text,
                    "filters": {"only_human_approved": False},
                    "query_type": "expert_review_query",
                },
                fallback_routes=["validation", "graph_query", "search"],
            )
        if features["numeric"]:
            return self._decision(
                route=self._pick_route(request, ["search", "graph_query", "validation"]),
                query_type=QueryRouteType.numeric_filter_query,
                confidence=0.87,
                reason="Detected numeric expressions, units or range language.",
                query_text=text,
                features=features,
                suggested_payload={
                    "query": text,
                    "filters": {"min_score": None, "include_conflicts": True, "include_rejected": True},
                },
                fallback_routes=["search", "validation", "graph_query"],
            )
        if features["comparison"]:
            return self._decision(
                route=self._pick_route(request, ["search", "semantic_search", "graph_query"]),
                query_type=QueryRouteType.comparison_query,
                confidence=0.84,
                reason="Detected comparison or contrast language.",
                query_text=text,
                features=features,
                suggested_payload={
                    "query": text,
                    "filters": {"result_type": ["entity", "relation", "fact"]},
                },
                fallback_routes=["semantic_search", "search", "graph_query"],
            )
        if features["summary"]:
            return self._decision(
                route=self._pick_route(request, ["semantic_search", "search", "graph_query"]),
                query_type=QueryRouteType.summary_query,
                confidence=0.8,
                reason="Detected summarization or overview intent.",
                query_text=text,
                features=features,
                suggested_payload={
                    "query": text,
                    "top_k": 5,
                },
                fallback_routes=["semantic_search", "search", "graph_query"],
            )
        if self._looks_semantic(text, tokens):
            return self._decision(
                route=self._pick_route(request, ["semantic_search", "search"]),
                query_type=QueryRouteType.semantic_search,
                confidence=0.77,
                reason="Natural-language question suggests semantic retrieval.",
                query_text=text,
                features=features,
                suggested_payload={
                    "query": text,
                    "top_k": 10,
                },
                fallback_routes=["semantic_search", "search"],
            )
        return self._decision(
            route=self._pick_route(request, ["search", "semantic_search"]),
            query_type=QueryRouteType.keyword_search,
            confidence=0.74,
            reason="No strong structural cues found, so keyword search is the safest default.",
            query_text=text,
            features=features,
            suggested_payload={
                "query": text,
                "filters": {},
                "top_k": 10,
            },
            fallback_routes=["search", "semantic_search"],
        )

    def _decision(
        self,
        *,
        route: str,
        query_type: QueryRouteType,
        confidence: float,
        reason: str,
        query_text: str,
        features: dict[str, bool],
        suggested_payload: dict[str, Any],
        fallback_routes: list[str],
    ) -> _Decision:
        return _Decision(
            route=route,
            query_type=query_type,
            confidence=confidence,
            reason=reason,
            suggested_payload=suggested_payload,
            fallback_routes=unique([route, *fallback_routes]),
            explanation={
                "query": query_text,
                "features": features,
                "reasoning": reason,
                "route_priority": [route, *fallback_routes],
            },
        )

    def _pick_route(self, request: QueryRouteRequest, candidates: list[str]) -> str:
        for candidate in candidates:
            if candidate == "graph_query" and request.allow_graph:
                return candidate
            if candidate == "search" and request.allow_search:
                return candidate
            if candidate == "semantic_search" and request.allow_semantic:
                return candidate
            if candidate == "validation" and request.allow_validation:
                return candidate
            if candidate == "contradictions" and request.allow_contradictions:
                return candidate
            if candidate == "expert_review" and request.allow_expert_review:
                return candidate
            if candidate == "graph":
                return candidate
        return "search"

    def _looks_numeric(self, text: str, tokens: list[str]) -> bool:
        if any(char.isdigit() for char in text):
            return True
        numeric_terms = {"%", "mg", "g", "kg", "ppm", "ph", "temperature", "pressure", "yield", "recovery"}
        if contains_any(tokens, numeric_terms):
            return True
        return contains_phrase(text.lower(), ["mg/l", "ppm", "ph ", " ph", "temperature", "pressure", "yield", "recovery"])

    def _looks_semantic(self, text: str, tokens: list[str]) -> bool:
        if len(tokens) >= 6:
            return True
        question_words = {"what", "why", "how", "что", "почему", "как", "какой", "какая", "какие"}
        if contains_any(tokens, question_words):
            return True
        return text.endswith("?") and len(tokens) >= 4
