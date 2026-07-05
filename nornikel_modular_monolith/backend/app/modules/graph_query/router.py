from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from app.modules._shared.cache import StatusCache

from .dependencies import get_graph_query_service
from .response import ModuleResponse
from .schemas import GraphExplainRequest, GraphNeighborsRequest, GraphPathRequest, GraphQueryFilters, GraphQueryRequest, GraphSubgraphRequest
from .service import GraphQueryService


_status_cache = StatusCache(ttl_seconds=5.0)

def get_graph_query_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/graph_query", tags=["graph_query"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: GraphQueryService = Depends(get_graph_query_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status(service: GraphQueryService = Depends(get_graph_query_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("graph_query", service.status)

    @router.get("/mock", response_model=ModuleResponse)
    def mock(service: GraphQueryService = Depends(get_graph_query_service)) -> ModuleResponse:
        return service.mock()

    @router.post("/run", response_model=ModuleResponse)
    def run(payload: GraphQueryRequest, service: GraphQueryService = Depends(get_graph_query_service)) -> ModuleResponse:
        return service.run(payload)

    @router.post("/query", response_model=ModuleResponse)
    def query(payload: GraphQueryRequest, service: GraphQueryService = Depends(get_graph_query_service)) -> ModuleResponse:
        return service.query(payload)

    @router.get("/neighbors/{node_id}", response_model=ModuleResponse)
    def neighbors(
        node_id: str,
        document_id: str | None = None,
        limit: int = 25,
        min_confidence: float | None = None,
        include_conflicts: bool = False,
        include_rejected: bool = False,
        only_human_approved: bool = False,
        node_type: list[str] = Query(default_factory=list),
        edge_type: list[str] = Query(default_factory=list),
        status: list[str] = Query(default_factory=list),
        service: GraphQueryService = Depends(get_graph_query_service),
    ) -> ModuleResponse:
        return service.neighbors(
            GraphNeighborsRequest(
                document_id=document_id,
                node_id=node_id,
                limit=limit,
                filters=GraphQueryFilters(
                    document_id=document_id,
                    node_type=node_type,
                    edge_type=edge_type,
                    status=status,
                    min_confidence=min_confidence,
                    include_conflicts=include_conflicts,
                    include_rejected=include_rejected,
                    only_human_approved=only_human_approved,
                ),
            )
        )

    @router.post("/path", response_model=ModuleResponse)
    def path(payload: GraphPathRequest, service: GraphQueryService = Depends(get_graph_query_service)) -> ModuleResponse:
        return service.path(payload)

    @router.post("/subgraph", response_model=ModuleResponse)
    def subgraph(payload: GraphSubgraphRequest, service: GraphQueryService = Depends(get_graph_query_service)) -> ModuleResponse:
        return service.subgraph(payload)

    @router.post("/explain", response_model=ModuleResponse)
    def explain(payload: GraphExplainRequest, service: GraphQueryService = Depends(get_graph_query_service)) -> ModuleResponse:
        return service.explain(payload)

    return router
