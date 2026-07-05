from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from app.modules._shared.cache import StatusCache

from .dependencies import get_parser_service
from .repository import ParsedDocumentNotFoundError
from .response import ModuleResponse
from .schemas import ParserRunRequest
from .service import ParserService


_status_cache = StatusCache(ttl_seconds=5.0)

def get_parser_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/parser", tags=["parser"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: ParserService = Depends(get_parser_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status_endpoint(service: ParserService = Depends(get_parser_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("parser", service.status)

    @router.get("/mock", response_model=ModuleResponse)
    def mock_endpoint(service: ParserService = Depends(get_parser_service)) -> ModuleResponse:
        return service.mock()

    @router.post("/run", response_model=ModuleResponse)
    def run_endpoint(
        payload: ParserRunRequest,
        service: ParserService = Depends(get_parser_service),
    ) -> ModuleResponse:
        return service.run(payload)

    @router.post("/parse-document", response_model=ModuleResponse)
    def parse_document_endpoint(
        payload: ParserRunRequest,
        service: ParserService = Depends(get_parser_service),
    ) -> ModuleResponse:
        return service.parse_document(payload)

    @router.get("/documents/{document_id}/pages", response_model=ModuleResponse)
    def pages_endpoint(
        document_id: str,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        service: ParserService = Depends(get_parser_service),
    ) -> ModuleResponse:
        try:
            return service.get_pages(document_id, limit=limit, offset=offset)
        except ParsedDocumentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Document '{document_id}' was not parsed.") from exc

    @router.get("/documents/{document_id}/blocks", response_model=ModuleResponse)
    def blocks_endpoint(
        document_id: str,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        service: ParserService = Depends(get_parser_service),
    ) -> ModuleResponse:
        try:
            return service.get_blocks(document_id, limit=limit, offset=offset)
        except ParsedDocumentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Document '{document_id}' was not parsed.") from exc

    @router.get("/documents/{document_id}/tables", response_model=ModuleResponse)
    def tables_endpoint(
        document_id: str,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        service: ParserService = Depends(get_parser_service),
    ) -> ModuleResponse:
        try:
            return service.get_tables(document_id, limit=limit, offset=offset)
        except ParsedDocumentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Document '{document_id}' was not parsed.") from exc

    @router.get("/documents/{document_id}/images", response_model=ModuleResponse)
    def images_endpoint(
        document_id: str,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        service: ParserService = Depends(get_parser_service),
    ) -> ModuleResponse:
        try:
            return service.get_images(document_id, limit=limit, offset=offset)
        except ParsedDocumentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Document '{document_id}' was not parsed.") from exc

    return router
