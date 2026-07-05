"""RAG Context router — exposes POST /api/v1/rag_context/build."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from .service import RAGContextService


class BuildContextRequest(BaseModel):
    query: str = Field(..., description="User question")
    document_id: str = Field(..., description="Document ID to search in")
    top_k: int = Field(5, ge=1, le=20, description="Top K results per source")


def get_rag_context_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/rag_context", tags=["rag_context"])

    @router.post("/build")
    def build_context(
        payload: BuildContextRequest,
        service: RAGContextService = Depends(RAGContextService),
    ) -> dict:
        result = service.build_context(
            query=payload.query,
            document_id=payload.document_id,
            top_k=payload.top_k,
        )
        return {
            "status": "ok",
            "data": result,
        }

    @router.get("/stats")
    def stats(service: RAGContextService = Depends(RAGContextService)) -> dict:
        return {
            "status": "ok",
            "data": service.stats(),
        }

    @router.post("/invalidate/{document_id}")
    def invalidate(
        document_id: str,
        service: RAGContextService = Depends(RAGContextService),
    ) -> dict:
        service.invalidate(document_id)
        return {"status": "ok", "data": {"invalidated": document_id}}

    return router
