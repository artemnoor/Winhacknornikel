from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from app.modules._shared.cache import StatusCache

from .dependencies import get_validation_service
from .repository import ValidationDocumentNotFoundError, ValidationSliceNotFoundError
from .response import ModuleResponse
from .schemas import EvaluateValidationRequest
from .service import ValidationService


_status_cache = StatusCache(ttl_seconds=5.0)

def get_validation_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/validation", tags=["validation"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: ValidationService = Depends(get_validation_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status_endpoint(service: ValidationService = Depends(get_validation_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("validation", service.status)

    @router.get("/mock", response_model=ModuleResponse)
    def mock_endpoint(service: ValidationService = Depends(get_validation_service)) -> ModuleResponse:
        return service.mock()

    @router.post("/run", response_model=ModuleResponse)
    def run_endpoint(
        payload: EvaluateValidationRequest,
        service: ValidationService = Depends(get_validation_service),
    ) -> ModuleResponse:
        return service.run(payload)

    @router.post("/validate", response_model=ModuleResponse)
    def validate_endpoint(
        payload: EvaluateValidationRequest,
        service: ValidationService = Depends(get_validation_service),
    ) -> ModuleResponse:
        return service.evaluate(payload)

    @router.post("/validate-entities", response_model=ModuleResponse)
    def validate_entities_endpoint(
        payload: EvaluateValidationRequest,
        service: ValidationService = Depends(get_validation_service),
    ) -> ModuleResponse:
        return service.validate_entities(payload)

    @router.post("/validate-relations", response_model=ModuleResponse)
    def validate_relations_endpoint(
        payload: EvaluateValidationRequest,
        service: ValidationService = Depends(get_validation_service),
    ) -> ModuleResponse:
        return service.validate_relations(payload)

    @router.get("/documents/{document_id}", response_model=ModuleResponse)
    def document_endpoint(
        document_id: str,
        service: ValidationService = Depends(get_validation_service),
    ) -> ModuleResponse:
        try:
            return service.get_document(document_id)
        except (ValidationDocumentNotFoundError, KeyError):
            # KeyError is raised by service.get_document when the file does not
            # exist (e.g. 0 items for this document). Return empty items so the
            # frontend can handle it gracefully instead of getting a 500 error.
            return ModuleResponse(
                status="ok",
                module="validation",
                version="1.0.0",
                data={"document_id": document_id, "items": [], "item_count": 0, "message": "No validation found for this document"},
            )

    @router.get("/slices/{slice_id}", response_model=ModuleResponse)
    def slice_endpoint(
        slice_id: str,
        service: ValidationService = Depends(get_validation_service),
    ) -> ModuleResponse:
        try:
            return service.get_slice(slice_id)
        except ValidationSliceNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Slice '{slice_id}' was not found.") from exc

    return router
