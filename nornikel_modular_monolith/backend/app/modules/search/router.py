from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from app.modules._shared.cache import StatusCache

from .dependencies import get_search_service
from .response import ModuleResponse
from .schemas import SearchIndexRequest, SearchQueryRequest
from .service import SearchService


_status_cache = StatusCache(ttl_seconds=5.0)

def get_search_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/search", tags=["search"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: SearchService = Depends(get_search_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status(service: SearchService = Depends(get_search_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("search", service.status)

    @router.get("/mock", response_model=ModuleResponse)
    def mock(service: SearchService = Depends(get_search_service)) -> ModuleResponse:
        return service.mock()

    @router.post("/run", response_model=ModuleResponse)
    def run(payload: SearchQueryRequest, service: SearchService = Depends(get_search_service)) -> ModuleResponse:
        return service.run(payload)

    @router.post("/index", response_model=ModuleResponse)
    def index(payload: SearchIndexRequest, service: SearchService = Depends(get_search_service)) -> ModuleResponse:
        return service.index(payload)

    @router.post("/query", response_model=ModuleResponse)
    def query(payload: SearchQueryRequest, service: SearchService = Depends(get_search_service)) -> ModuleResponse:
        return service.query(payload)

    @router.get("/documents/{document_id}", response_model=ModuleResponse)
    def document(document_id: str, service: SearchService = Depends(get_search_service)) -> ModuleResponse:
        try:
            return service.get_document(document_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"Document '{document_id}' was not found.") from exc

    @router.get("/stats", response_model=ModuleResponse)
    def stats(service: SearchService = Depends(get_search_service)) -> ModuleResponse:
        return service.stats()

    return router
