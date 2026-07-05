from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from app.modules._shared.cache import StatusCache

from .dependencies import get_fact_versioning_service
from .repository import FactNotFoundError, FactVersionNotFoundError
from .response import ModuleResponse
from .schemas import ArchiveVersionRequest, CompareVersionsRequest, CreateVersionRequest, RejectVersionRequest
from .service import FactVersioningService


_status_cache = StatusCache(ttl_seconds=5.0)

def get_fact_versioning_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/fact_versioning", tags=["fact_versioning"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: FactVersioningService = Depends(get_fact_versioning_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status_endpoint(service: FactVersioningService = Depends(get_fact_versioning_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("fact_versioning", service.status)

    @router.get("/mock", response_model=ModuleResponse)
    def mock_endpoint(service: FactVersioningService = Depends(get_fact_versioning_service)) -> ModuleResponse:
        return service.mock()

    @router.post("/run", response_model=ModuleResponse)
    def run_endpoint(
        payload: CreateVersionRequest,
        service: FactVersioningService = Depends(get_fact_versioning_service),
    ) -> ModuleResponse:
        return service.run(payload)

    @router.post("/create-version", response_model=ModuleResponse)
    def create_version_endpoint(
        payload: CreateVersionRequest,
        service: FactVersioningService = Depends(get_fact_versioning_service),
    ) -> ModuleResponse:
        return service.create_version(payload)

    @router.get("/facts/{fact_id}/versions", response_model=ModuleResponse)
    def versions_endpoint(
        fact_id: str,
        service: FactVersioningService = Depends(get_fact_versioning_service),
    ) -> ModuleResponse:
        try:
            return service.list_versions(fact_id)
        except FactNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Fact '{fact_id}' was not found.") from exc

    @router.get("/versions/{version_id}", response_model=ModuleResponse)
    def version_endpoint(
        version_id: str,
        service: FactVersioningService = Depends(get_fact_versioning_service),
    ) -> ModuleResponse:
        try:
            return service.get_version(version_id)
        except FactVersionNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Version '{version_id}' was not found.") from exc

    @router.post("/compare", response_model=ModuleResponse)
    def compare_endpoint(
        payload: CompareVersionsRequest,
        service: FactVersioningService = Depends(get_fact_versioning_service),
    ) -> ModuleResponse:
        return service.compare(payload)

    @router.post("/archive", response_model=ModuleResponse)
    def archive_endpoint(
        payload: ArchiveVersionRequest,
        service: FactVersioningService = Depends(get_fact_versioning_service),
    ) -> ModuleResponse:
        return service.archive_version(payload)

    @router.post("/reject", response_model=ModuleResponse)
    def reject_endpoint(
        payload: RejectVersionRequest,
        service: FactVersioningService = Depends(get_fact_versioning_service),
    ) -> ModuleResponse:
        return service.reject_version(payload)

    return router
