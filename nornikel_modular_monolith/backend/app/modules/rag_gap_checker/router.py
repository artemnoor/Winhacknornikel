"""Router for rag_gap_checker module."""
from __future__ import annotations
from fastapi import APIRouter, Depends, Query
from .dependencies import get_gap_checker_service
from .response import ModuleResponse
from .schemas import GapCheckRequest
from .service import GapCheckerService

_status_cache = None  # lazy init


def get_gap_checker_router() -> APIRouter:
    global _status_cache
    from app.modules._shared.cache import StatusCache
    _status_cache = StatusCache(ttl_seconds=5.0)

    router = APIRouter(prefix="/api/v1/rag_gap_checker", tags=["rag_gap_checker"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: GapCheckerService = Depends(get_gap_checker_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status_endpoint(service: GapCheckerService = Depends(get_gap_checker_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("rag_gap_checker", service.status)

    @router.get("/mock", response_model=ModuleResponse)
    def mock_endpoint(service: GapCheckerService = Depends(get_gap_checker_service)) -> ModuleResponse:
        return service.mock()

    @router.post("/run", response_model=ModuleResponse)
    def run_endpoint(payload: GapCheckRequest, service: GapCheckerService = Depends(get_gap_checker_service)) -> ModuleResponse:
        return service.run(payload)

    @router.post("/check", response_model=ModuleResponse)
    def check_endpoint(payload: GapCheckRequest, service: GapCheckerService = Depends(get_gap_checker_service)) -> ModuleResponse:
        return service.check_gaps(payload)

    @router.get("/candidates", response_model=ModuleResponse)
    def candidates_endpoint(
        document_id: str | None = Query(default=None),
        service: GapCheckerService = Depends(get_gap_checker_service),
    ) -> ModuleResponse:
        return service.get_candidates(document_id=document_id)

    @router.post("/export-to-pipeline", response_model=ModuleResponse)
    def export_endpoint(
        payload: dict,
        service: GapCheckerService = Depends(get_gap_checker_service),
    ) -> ModuleResponse:
        """Export candidates to downstream pipeline format.

        Transforms candidates into entities/relations/confidence_inputs/validation_inputs
        ready for: confidence → validation → expert_review → graph.

        Rules:
          - status = candidate (never green)
          - source_module = rag_gap_checker
          - requires_review = True
          - Ambiguous candidates are skipped (need disambiguation first)
          - Already exported candidates are skipped (dedup)
        """
        document_id = payload.get("document_id", "")
        limit = payload.get("limit", 20)
        if not document_id:
            from fastapi import HTTPException
            raise HTTPException(status_code=400, detail="document_id is required")
        return service.export_to_pipeline(document_id, limit=limit)

    return router
