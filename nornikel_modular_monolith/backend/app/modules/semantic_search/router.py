from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from app.modules._shared.cache import StatusCache

from .dependencies import get_semantic_search_service
from .response import ModuleResponse
from .schemas import SemanticSearchIndexRequest, SemanticSearchQueryRequest, SemanticSearchSimilarRequest
from .service import SemanticSearchService


_status_cache = StatusCache(ttl_seconds=5.0)

def get_semantic_search_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/semantic_search", tags=["semantic_search"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: SemanticSearchService = Depends(get_semantic_search_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status(service: SemanticSearchService = Depends(get_semantic_search_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("semantic_search", service.status)

    @router.get("/mock", response_model=ModuleResponse)
    def mock(service: SemanticSearchService = Depends(get_semantic_search_service)) -> ModuleResponse:
        return service.mock()

    @router.post("/run", response_model=ModuleResponse)
    def run(payload: SemanticSearchQueryRequest, service: SemanticSearchService = Depends(get_semantic_search_service)) -> ModuleResponse:
        return service.run(payload)

    @router.post("/index", response_model=ModuleResponse)
    def index(payload: SemanticSearchIndexRequest, service: SemanticSearchService = Depends(get_semantic_search_service)) -> ModuleResponse:
        return service.index(payload)

    @router.post("/query", response_model=ModuleResponse)
    def query(payload: SemanticSearchQueryRequest, service: SemanticSearchService = Depends(get_semantic_search_service)) -> ModuleResponse:
        return service.query(payload)

    @router.post("/similar", response_model=ModuleResponse)
    def similar(payload: SemanticSearchSimilarRequest, service: SemanticSearchService = Depends(get_semantic_search_service)) -> ModuleResponse:
        return service.similar(payload)

    @router.get("/documents/{document_id}", response_model=ModuleResponse)
    def document(document_id: str, service: SemanticSearchService = Depends(get_semantic_search_service)) -> ModuleResponse:
        try:
            return service.get_document(document_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"Document '{document_id}' was not found.") from exc

    @router.get("/stats", response_model=ModuleResponse)
    def stats(service: SemanticSearchService = Depends(get_semantic_search_service)) -> ModuleResponse:
        return service.stats()

    @router.post("/yandex-search", response_model=ModuleResponse)
    def yandex_search_endpoint(
        payload: dict,
        service: SemanticSearchService = Depends(get_semantic_search_service),
    ) -> ModuleResponse:
        """Semantic search using configurable embedding provider (Yandex/local/mock).

        - Indexes ALL slices (not just first 15) with batch embeddings + cache.
        - Provider: SEMANTIC_SEARCH_PROVIDER env (yandex|local|mock|auto).
        - Cache: file-backed, keyed by text hash + provider + model.
        """
        from app.modules._shared.response import build_response
        from app.integration.embedding_provider import (
            embed_query, embed_batch, cosine_similarity, get_provider, cache_stats,
        )

        query = payload.get("query", "")
        document_id = payload.get("document_id", "")
        limit = payload.get("limit", 5)

        if not query or not document_id:
            return build_response(
                status="failed", module="semantic_search",
                errors=["query and document_id are required"],
            )

        provider = get_provider()
        if provider == "mock" and not payload.get("allow_mock", False):
            return build_response(
                status="failed", module="semantic_search",
                errors=["No embedding provider configured. Set YANDEX_API_KEY, install sentence-transformers, or use TF-IDF."],
            )

        # Get ALL slices from slicer cache
        from pathlib import Path
        import json
        slicer_cache = Path(service.settings.cache_dir).parent / "slicer" / document_id / "slicer.json"
        if not slicer_cache.exists():
            return build_response(
                status="failed", module="semantic_search",
                errors=[f"Slices not found for document '{document_id}'. Run pipeline first."],
            )

        try:
            slicer_data = json.loads(slicer_cache.read_text(encoding="utf-8"))
            slices = slicer_data.get("slices", [])
        except Exception as e:
            return build_response(
                status="failed", module="semantic_search",
                errors=[f"Failed to load slices: {e}"],
            )

        if not slices:
            return build_response(
                status="ok", module="semantic_search",
                data={"items": [], "count": 0, "message": "No slices found"},
            )

        # Embed query
        query_emb = embed_query(query)
        if not query_emb:
            return build_response(
                status="failed", module="semantic_search",
                errors=["Failed to embed query"],
            )

        # Embed ALL slices (batch with cache — no limit)
        slice_texts = [s.get("text", "")[:500] for s in slices]
        slice_titles = [s.get("title", "") for s in slices]
        slice_ids = [s.get("slice_id", "") for s in slices]
        slice_pages = [s.get("page_start", 1) for s in slices]

        doc_embs = embed_batch(slice_texts, model_type="doc", doc_id=document_id)

        # Score + calibrate
        scored = []
        for i, emb in enumerate(doc_embs):
            if emb is None:
                continue
            score = cosine_similarity(query_emb, emb)
            scored.append({
                "slice_id": slice_ids[i],
                "title": slice_titles[i],
                "text": slice_texts[i][:300],
                "page": slice_pages[i],
                "score": round(score, 4),
                "match_level": "high" if score >= 0.50 else "medium" if score >= 0.30 else "weak",
            })

        scored.sort(key=lambda x: x["score"], reverse=True)
        top = scored[:limit]

        # Score calibration info
        top_score = top[0]["score"] if top else 0
        score_gap = (top[0]["score"] - top[1]["score"]) if len(top) >= 2 else None

        return build_response(
            status="real",
            module="semantic_search",
            data={
                "items": top,
                "count": len(top),
                "total_searched": len(scored),
                "embedding_provider": provider,
                "query": query,
                "top_score": top_score,
                "score_gap": score_gap,
                "cache_stats": cache_stats(),
            },
            confidence=top_score,
        )

    return router
