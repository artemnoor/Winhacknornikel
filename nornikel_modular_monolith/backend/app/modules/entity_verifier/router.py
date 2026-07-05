"""Entity Verifier router."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from app.modules._shared.cache import StatusCache
from app.modules.entity_verifier.dependencies import get_entity_verifier_service
from app.modules.entity_verifier.response import ModuleResponse, build_response
from app.modules.entity_verifier.schemas import EntityVerifierRequest
from app.modules.entity_verifier.service import EntityVerifierService

_status_cache = StatusCache(ttl_seconds=5.0)


def get_entity_verifier_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/entity_verifier", tags=["entity_verifier"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: EntityVerifierService = Depends(get_entity_verifier_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status_endpoint(service: EntityVerifierService = Depends(get_entity_verifier_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("entity_verifier", service.status)

    @router.get("/mock", response_model=ModuleResponse)
    def mock_endpoint(service: EntityVerifierService = Depends(get_entity_verifier_service)) -> ModuleResponse:
        return service.mock()

    @router.post("/run", response_model=ModuleResponse)
    def run_endpoint(
        payload: EntityVerifierRequest,
        service: EntityVerifierService = Depends(get_entity_verifier_service),
    ) -> ModuleResponse:
        return service.verify(payload)

    @router.get("/audit/{document_id}", response_model=ModuleResponse)
    def audit_endpoint(
        document_id: str,
        limit: int = 100,
        service: EntityVerifierService = Depends(get_entity_verifier_service),
    ) -> ModuleResponse:
        entries = service.repository.list_audit_entries(document_id=document_id, limit=limit)
        return build_response(
            status="ok",
            version=service.settings.version,
            data={"document_id": document_id, "entries": entries, "count": len(entries)},
        )

    return router
