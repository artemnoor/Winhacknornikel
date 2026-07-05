from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from app.modules._shared.cache import StatusCache

from .dependencies import get_slicer_service
from .repository import SlicedDocumentNotFoundError, SlicerSliceNotFoundError
from .response import ModuleResponse
from .schemas import SlicerRunRequest
from .service import SlicerService


_status_cache = StatusCache(ttl_seconds=5.0)

def get_slicer_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/slicer", tags=["slicer"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: SlicerService = Depends(get_slicer_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status_endpoint(service: SlicerService = Depends(get_slicer_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("slicer", service.status)

    @router.get("/mock", response_model=ModuleResponse)
    def mock_endpoint(service: SlicerService = Depends(get_slicer_service)) -> ModuleResponse:
        return service.mock()

    @router.post("/run", response_model=ModuleResponse)
    async def run_endpoint(
        request: Request,
        service: SlicerService = Depends(get_slicer_service),
    ) -> ModuleResponse:
        payload = SlicerRunRequest.model_validate(await request.json())
        return service.run(payload)

    @router.post("/slice-document", response_model=ModuleResponse)
    async def slice_document_endpoint(
        request: Request,
        service: SlicerService = Depends(get_slicer_service),
    ) -> ModuleResponse:
        payload = SlicerRunRequest.model_validate(await request.json())
        return service.slice_document(payload)

    @router.get("/documents/{document_id}/slices", response_model=ModuleResponse)
    def document_slices_endpoint(
        document_id: str,
        service: SlicerService = Depends(get_slicer_service),
    ) -> ModuleResponse:
        try:
            return service.get_slices(document_id)
        except SlicedDocumentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Document '{document_id}' was not sliced.") from exc

    @router.get("/slices/{slice_id}", response_model=ModuleResponse)
    def slice_endpoint(
        slice_id: str,
        service: SlicerService = Depends(get_slicer_service),
    ) -> ModuleResponse:
        try:
            return service.get_slice(slice_id)
        except SlicerSliceNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Slice '{slice_id}' was not found.") from exc

    return router
