from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from app.modules._shared.cache import StatusCache

from .dependencies import get_ocr_service
from .repository import OcrDocumentNotFoundError
from .response import ModuleResponse
from .schemas import OcrRunRequest
from .service import OcrService


_status_cache = StatusCache(ttl_seconds=5.0)

def get_ocr_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/ocr", tags=["ocr"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: OcrService = Depends(get_ocr_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status_endpoint(service: OcrService = Depends(get_ocr_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("ocr", service.status)

    @router.get("/mock", response_model=ModuleResponse)
    def mock_endpoint(service: OcrService = Depends(get_ocr_service)) -> ModuleResponse:
        return service.mock()

    @router.post("/run", response_model=ModuleResponse)
    def run_endpoint(
        payload: OcrRunRequest,
        service: OcrService = Depends(get_ocr_service),
    ) -> ModuleResponse:
        return service.run(payload)

    @router.post("/run-page", response_model=ModuleResponse)
    def run_page_endpoint(
        payload: OcrRunRequest,
        service: OcrService = Depends(get_ocr_service),
    ) -> ModuleResponse:
        return service.run_page(payload)

    @router.post("/run-document", response_model=ModuleResponse)
    def run_document_endpoint(
        payload: OcrRunRequest,
        service: OcrService = Depends(get_ocr_service),
    ) -> ModuleResponse:
        return service.run_document(payload)

    @router.get("/documents/{document_id}/ocr-blocks", response_model=ModuleResponse)
    def ocr_blocks_endpoint(
        document_id: str,
        service: OcrService = Depends(get_ocr_service),
    ) -> ModuleResponse:
        try:
            return service.get_ocr_blocks(document_id)
        except OcrDocumentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"OCR document '{document_id}' was not found.") from exc

    return router

