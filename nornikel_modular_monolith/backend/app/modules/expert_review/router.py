from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from app.modules._shared.cache import StatusCache

from .dependencies import get_expert_review_service
from .repository import ReviewNotFoundError
from .response import ModuleResponse
from .schemas import ExpertReviewRequest
from .service import ExpertReviewService


_status_cache = StatusCache(ttl_seconds=5.0)

def get_expert_review_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/expert_review", tags=["expert_review"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: ExpertReviewService = Depends(get_expert_review_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status_endpoint(service: ExpertReviewService = Depends(get_expert_review_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("expert_review", service.status)

    @router.get("/mock", response_model=ModuleResponse)
    def mock_endpoint(service: ExpertReviewService = Depends(get_expert_review_service)) -> ModuleResponse:
        return service.mock()

    @router.post("/run", response_model=ModuleResponse)
    def run_endpoint(
        payload: ExpertReviewRequest,
        service: ExpertReviewService = Depends(get_expert_review_service),
    ) -> ModuleResponse:
        return service.run(payload)

    @router.post("/review", response_model=ModuleResponse)
    def review_endpoint(
        payload: ExpertReviewRequest,
        service: ExpertReviewService = Depends(get_expert_review_service),
    ) -> ModuleResponse:
        return service.review(payload)

    @router.post("/approve", response_model=ModuleResponse)
    def approve_endpoint(
        payload: ExpertReviewRequest,
        service: ExpertReviewService = Depends(get_expert_review_service),
    ) -> ModuleResponse:
        return service.approve(payload)

    @router.post("/reject", response_model=ModuleResponse)
    def reject_endpoint(
        payload: ExpertReviewRequest,
        service: ExpertReviewService = Depends(get_expert_review_service),
    ) -> ModuleResponse:
        return service.reject(payload)

    @router.post("/request-changes", response_model=ModuleResponse)
    def request_changes_endpoint(
        payload: ExpertReviewRequest,
        service: ExpertReviewService = Depends(get_expert_review_service),
    ) -> ModuleResponse:
        return service.request_changes(payload)

    @router.post("/resolve-contradiction", response_model=ModuleResponse)
    def resolve_contradiction_endpoint(
        payload: ExpertReviewRequest,
        service: ExpertReviewService = Depends(get_expert_review_service),
    ) -> ModuleResponse:
        return service.resolve_contradiction(payload)

    @router.get("/pending", response_model=ModuleResponse)
    def pending_endpoint(
        service: ExpertReviewService = Depends(get_expert_review_service),
        document_id: str | None = Query(default=None),
        target_type: str | None = Query(default=None),
        status: str | None = Query(default=None),
        reviewer_id: str | None = Query(default=None),
    ) -> ModuleResponse:
        return service.get_pending(
            document_id=document_id,
            target_type=target_type,
            status=status,
            reviewer_id=reviewer_id,
        )

    @router.get("/documents/{document_id}", response_model=ModuleResponse)
    def document_endpoint(
        document_id: str,
        service: ExpertReviewService = Depends(get_expert_review_service),
    ) -> ModuleResponse:
        return service.get_document(document_id)

    @router.get("/reviews/{review_id}", response_model=ModuleResponse)
    def review_by_id_endpoint(
        review_id: str,
        service: ExpertReviewService = Depends(get_expert_review_service),
    ) -> ModuleResponse:
        try:
            return service.get_review(review_id)
        except ReviewNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Review '{review_id}' was not found.") from exc

    return router
