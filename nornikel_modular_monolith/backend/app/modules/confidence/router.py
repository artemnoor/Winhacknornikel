from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from app.modules._shared.cache import StatusCache

from .dependencies import get_confidence_service
from .repository import ConfidenceDocumentNotFoundError, ConfidenceSliceNotFoundError
from .response import ModuleResponse
from .schemas import EvaluateConfidenceRequest, EvaluateEntitiesRequest, EvaluateRelationsRequest
from .service import ConfidenceService


_status_cache = StatusCache(ttl_seconds=5.0)

def get_confidence_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/confidence", tags=["confidence"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: ConfidenceService = Depends(get_confidence_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status_endpoint(service: ConfidenceService = Depends(get_confidence_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("confidence", service.status)

    @router.get("/mock", response_model=ModuleResponse)
    def mock_endpoint(service: ConfidenceService = Depends(get_confidence_service)) -> ModuleResponse:
        return service.mock()

    @router.post("/run", response_model=ModuleResponse)
    def run_endpoint(
        payload: EvaluateConfidenceRequest,
        service: ConfidenceService = Depends(get_confidence_service),
    ) -> ModuleResponse:
        return service.run(payload)

    @router.post("/evaluate", response_model=ModuleResponse)
    def evaluate_endpoint(
        payload: EvaluateConfidenceRequest,
        service: ConfidenceService = Depends(get_confidence_service),
    ) -> ModuleResponse:
        return service.evaluate(payload)

    @router.post("/evaluate-entities", response_model=ModuleResponse)
    def evaluate_entities_endpoint(
        payload: EvaluateEntitiesRequest,
        service: ConfidenceService = Depends(get_confidence_service),
    ) -> ModuleResponse:
        return service.evaluate_entities(payload)

    @router.post("/evaluate-relations", response_model=ModuleResponse)
    def evaluate_relations_endpoint(
        payload: EvaluateRelationsRequest,
        service: ConfidenceService = Depends(get_confidence_service),
    ) -> ModuleResponse:
        return service.evaluate_relations(payload)

    @router.get("/documents/{document_id}", response_model=ModuleResponse)
    def document_endpoint(
        document_id: str,
        service: ConfidenceService = Depends(get_confidence_service),
    ) -> ModuleResponse:
        try:
            return service.get_document(document_id)
        except (ConfidenceDocumentNotFoundError, KeyError):
            # KeyError is raised by service.get_document when the file does not
            # exist (e.g. 0 items for this document). Return empty items so the
            # frontend can handle it gracefully instead of getting a 500 error.
            return ModuleResponse(
                status="ok",
                module="confidence",
                version="1.0.0",
                data={"document_id": document_id, "items": [], "item_count": 0, "message": "No confidence found for this document"},
            )

    @router.get("/slices/{slice_id}", response_model=ModuleResponse)
    def slice_endpoint(
        slice_id: str,
        service: ConfidenceService = Depends(get_confidence_service),
    ) -> ModuleResponse:
        try:
            return service.get_slice(slice_id)
        except ConfidenceSliceNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Slice '{slice_id}' was not found.") from exc

    return router

