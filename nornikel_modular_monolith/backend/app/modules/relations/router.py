from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from app.modules._shared.cache import StatusCache

from .dependencies import get_relations_service
from .repository import RelationsDocumentNotFoundError, RelationsSliceNotFoundError
from .response import ModuleResponse
from .schemas import ExtractFromDataRequest, ExtractFromSlicesRequest, RelationsRunRequest
from .service import RelationsService


_status_cache = StatusCache(ttl_seconds=5.0)

def get_relations_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/relations", tags=["relations"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: RelationsService = Depends(get_relations_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status_endpoint(service: RelationsService = Depends(get_relations_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("relations", service.status)

    @router.get("/mock", response_model=ModuleResponse)
    def mock_endpoint(service: RelationsService = Depends(get_relations_service)) -> ModuleResponse:
        return service.mock()

    @router.post("/run", response_model=ModuleResponse)
    def run_endpoint(
        payload: RelationsRunRequest,
        service: RelationsService = Depends(get_relations_service),
    ) -> ModuleResponse:
        return service.run(payload)

    @router.post("/extract-from-data", response_model=ModuleResponse)
    def extract_from_data_endpoint(
        payload: ExtractFromDataRequest,
        service: RelationsService = Depends(get_relations_service),
    ) -> ModuleResponse:
        return service.extract_from_data(payload)

    @router.post("/extract-from-slices", response_model=ModuleResponse)
    def extract_from_slices_endpoint(
        payload: ExtractFromSlicesRequest,
        service: RelationsService = Depends(get_relations_service),
    ) -> ModuleResponse:
        return service.extract_from_slices(payload)

    @router.get("/documents/{document_id}", response_model=ModuleResponse)
    def document_endpoint(
        document_id: str,
        service: RelationsService = Depends(get_relations_service),
    ) -> ModuleResponse:
        try:
            return service.get_document(document_id)
        except (RelationsDocumentNotFoundError, KeyError):
            # KeyError is raised by service.get_document when the file doesn't
            # exist (e.g. relations=0 for this document). Return empty items
            # so the frontend can handle it gracefully instead of getting 500.
            return ModuleResponse(
                status="ok",
                module="relations",
                version="1.0.0",
                data={"document_id": document_id, "items": [], "item_count": 0, "relation_count": 0, "by_slice": {}, "by_page": {}, "message": "No relations found for this document"},
            )

    @router.get("/slices/{slice_id}", response_model=ModuleResponse)
    def slice_endpoint(
        slice_id: str,
        service: RelationsService = Depends(get_relations_service),
    ) -> ModuleResponse:
        try:
            return service.get_slice(slice_id)
        except (RelationsSliceNotFoundError, KeyError) as exc:
            raise HTTPException(status_code=404, detail=f"Slice '{slice_id}' was not found.") from exc

    return router

