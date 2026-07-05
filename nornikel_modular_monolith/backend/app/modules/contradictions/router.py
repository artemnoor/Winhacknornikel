from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from app.modules._shared.cache import StatusCache

from .dependencies import get_contradictions_service
from .repository import ContradictionDocumentNotFoundError, ContradictionNotFoundError, ContradictionSliceNotFoundError
from .response import ModuleResponse
from .schemas import EvaluateContradictionsRequest
from .service import ContradictionsService


_status_cache = StatusCache(ttl_seconds=5.0)

def get_contradictions_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/contradictions", tags=["contradictions"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: ContradictionsService = Depends(get_contradictions_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status_endpoint(service: ContradictionsService = Depends(get_contradictions_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("contradictions", service.status)

    @router.get("/mock", response_model=ModuleResponse)
    def mock_endpoint(service: ContradictionsService = Depends(get_contradictions_service)) -> ModuleResponse:
        return service.mock()

    @router.post("/run", response_model=ModuleResponse)
    def run_endpoint(
        payload: EvaluateContradictionsRequest,
        service: ContradictionsService = Depends(get_contradictions_service),
    ) -> ModuleResponse:
        return service.run(payload)

    @router.post("/detect", response_model=ModuleResponse)
    def detect_endpoint(
        payload: EvaluateContradictionsRequest,
        service: ContradictionsService = Depends(get_contradictions_service),
    ) -> ModuleResponse:
        return service.detect(payload)

    @router.get("/documents/{document_id}", response_model=ModuleResponse)
    def document_endpoint(
        document_id: str,
        service: ContradictionsService = Depends(get_contradictions_service),
    ) -> ModuleResponse:
        try:
            return service.get_document(document_id)
        except (ContradictionDocumentNotFoundError, KeyError):
            # KeyError is raised by service.get_document when the file does not
            # exist (e.g. 0 items for this document). Return empty items so the
            # frontend can handle it gracefully instead of getting a 500 error.
            return ModuleResponse(
                status="ok",
                module="contradictions",
                version="1.0.0",
                data={"document_id": document_id, "items": [], "item_count": 0, "message": "No contradictions found for this document"},
            )

    @router.get("/slices/{slice_id}", response_model=ModuleResponse)
    def slice_endpoint(
        slice_id: str,
        service: ContradictionsService = Depends(get_contradictions_service),
    ) -> ModuleResponse:
        try:
            return service.get_slice(slice_id)
        except ContradictionSliceNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Slice '{slice_id}' was not found.") from exc

    @router.get("/{contradiction_id}", response_model=ModuleResponse)
    def contradiction_endpoint(
        contradiction_id: str,
        service: ContradictionsService = Depends(get_contradictions_service),
    ) -> ModuleResponse:
        try:
            return service.get_contradiction(contradiction_id)
        except ContradictionNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Contradiction '{contradiction_id}' was not found.") from exc

    return router
