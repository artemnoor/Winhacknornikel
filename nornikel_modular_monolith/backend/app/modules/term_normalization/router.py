from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from app.modules._shared.cache import StatusCache

from .dependencies import get_term_normalization_service
from .repository import TermDictionaryNotFoundError
from .response import ModuleResponse
from .schemas import NormalizeTermsRequest, NormalizeTextRequest, TermNormalizationRunRequest
from .service import TermNormalizationService


_status_cache = StatusCache(ttl_seconds=5.0)

def get_term_normalization_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/term_normalization", tags=["term_normalization"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: TermNormalizationService = Depends(get_term_normalization_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status_endpoint(service: TermNormalizationService = Depends(get_term_normalization_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("term_normalization", service.status)

    @router.get("/mock", response_model=ModuleResponse)
    def mock_endpoint(service: TermNormalizationService = Depends(get_term_normalization_service)) -> ModuleResponse:
        return service.mock()

    @router.post("/run", response_model=ModuleResponse)
    def run_endpoint(
        payload: TermNormalizationRunRequest,
        service: TermNormalizationService = Depends(get_term_normalization_service),
    ) -> ModuleResponse:
        return service.run(payload)

    @router.post("/normalize-text", response_model=ModuleResponse)
    def normalize_text_endpoint(
        payload: NormalizeTextRequest,
        service: TermNormalizationService = Depends(get_term_normalization_service),
    ) -> ModuleResponse:
        return service.normalize_text(payload)

    @router.post("/normalize-terms", response_model=ModuleResponse)
    def normalize_terms_endpoint(
        payload: NormalizeTermsRequest,
        service: TermNormalizationService = Depends(get_term_normalization_service),
    ) -> ModuleResponse:
        return service.normalize_terms(payload)

    @router.get("/dictionaries", response_model=ModuleResponse)
    def dictionaries_endpoint(service: TermNormalizationService = Depends(get_term_normalization_service)) -> ModuleResponse:
        return service.get_dictionaries()

    @router.get("/terms/{term_id}", response_model=ModuleResponse)
    def term_endpoint(
        term_id: str,
        service: TermNormalizationService = Depends(get_term_normalization_service),
    ) -> ModuleResponse:
        try:
            return ModuleResponse(
                status="ok",
                data=service.get_term(term_id).model_dump(mode="json"),
            )
        except TermDictionaryNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Term '{term_id}' was not found.") from exc

    return router
