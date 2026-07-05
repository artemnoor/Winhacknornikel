from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from app.modules._shared.cache import StatusCache

from .dependencies import get_graph_service
from .repository import GraphDocumentNotFoundError, GraphEdgeNotFoundError, GraphNodeNotFoundError
from .response import ModuleResponse
from .schemas import BuildGraphRequest, ExportGraphRequest, GraphUpsertRequest
from .service import GraphService


_status_cache = StatusCache(ttl_seconds=5.0)

def get_graph_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/graph", tags=["graph"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: GraphService = Depends(get_graph_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status_endpoint(service: GraphService = Depends(get_graph_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("graph", service.status)

    @router.get("/mock", response_model=ModuleResponse)
    def mock_endpoint(service: GraphService = Depends(get_graph_service)) -> ModuleResponse:
        return service.mock()

    @router.post("/run", response_model=ModuleResponse)
    def run_endpoint(
        payload: BuildGraphRequest,
        service: GraphService = Depends(get_graph_service),
    ) -> ModuleResponse:
        return service.run(payload)

    @router.post("/build", response_model=ModuleResponse)
    def build_endpoint(
        payload: BuildGraphRequest,
        service: GraphService = Depends(get_graph_service),
    ) -> ModuleResponse:
        return service.build(payload)

    @router.post("/upsert", response_model=ModuleResponse)
    def upsert_endpoint(
        payload: GraphUpsertRequest,
        service: GraphService = Depends(get_graph_service),
    ) -> ModuleResponse:
        return service.upsert(payload)

    @router.get("/documents/{document_id}", response_model=ModuleResponse)
    def document_endpoint(
        document_id: str,
        service: GraphService = Depends(get_graph_service),
    ) -> ModuleResponse:
        try:
            return service.get_document(document_id)
        except GraphDocumentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Document '{document_id}' was not found.") from exc

    @router.get("/nodes/{node_id}", response_model=ModuleResponse)
    def node_endpoint(
        node_id: str,
        service: GraphService = Depends(get_graph_service),
    ) -> ModuleResponse:
        try:
            return service.get_node(node_id)
        except GraphNodeNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Node '{node_id}' was not found.") from exc

    @router.get("/edges/{edge_id}", response_model=ModuleResponse)
    def edge_endpoint(
        edge_id: str,
        service: GraphService = Depends(get_graph_service),
    ) -> ModuleResponse:
        try:
            return service.get_edge(edge_id)
        except GraphEdgeNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Edge '{edge_id}' was not found.") from exc

    @router.get("/stats", response_model=ModuleResponse)
    def stats_endpoint(service: GraphService = Depends(get_graph_service)) -> ModuleResponse:
        return service.stats()

    @router.post("/export", response_model=ModuleResponse)
    def export_endpoint(
        payload: ExportGraphRequest,
        service: GraphService = Depends(get_graph_service),
    ) -> ModuleResponse:
        return service.export(payload)

    return router
