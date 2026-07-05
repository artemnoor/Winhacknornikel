"""Modular monolith entrypoint for the «Научный клубок» project.

This FastAPI application mounts 18 real modules across four integration groups:

Group 1 (Фундамент документов):
  - documents  → /api/v1/documents
  - storage    → /api/v1/storage
  - parser     → /api/v1/parser
  - ocr        → /api/v1/ocr
  - slicer     → /api/v1/slicer

Group 2 (Смысловое извлечение):
  - term_normalization → /api/v1/term_normalization
  - entities           → /api/v1/entities
  - relations          → /api/v1/relations
  - confidence         → /api/v1/confidence

Group 3 (Проверка и экспертное подтверждение):
  - validation       → /api/v1/validation
  - contradictions   → /api/v1/contradictions
  - fact_versioning  → /api/v1/fact_versioning
  - expert_review    → /api/v1/expert_review

Group 4 (Граф и поиск):
  - graph            → /api/v1/graph
  - graph_query      → /api/v1/graph_query
  - search           → /api/v1/search
  - semantic_search  → /api/v1/semantic_search
  - query_router     → /api/v1/query_router

Each module preserves the base contract:
  GET  /api/v1/{module}/health
  GET  /api/v1/{module}/status
  GET  /api/v1/{module}/mock
  POST /api/v1/{module}/run

Group 4 rules enforced via module design + integration adapter:
  - graph does NOT set green/human_approved (only preserves them from upstream)
  - graph_query is read-only (no mutation of graph state)
  - search/semantic_search return paginated results (no huge dumps)
  - semantic_search falls back to lexical matching when sentence-transformers unavailable
  - query_router is rule-based MVP (no LLM required)
  - backend alias adapter (`app.integration.backend_alias`) makes graph_query's
    absolute imports `from backend.app.modules.graph...` work without changing
    the module's source code.
"""
from __future__ import annotations

import os
from pathlib import Path

# Register `backend` as alias for `app` BEFORE importing Group 4 modules,
# because graph_query uses absolute imports `from backend.app.modules.graph...`.
from app.integration.backend_alias import register_backend_alias

register_backend_alias()

# Load .env file for Yandex API credentials (YANDEX_API_KEY, YANDEX_FOLDER_ID)
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.modules._shared.cache import ttl_cached
from app.modules.documents.config import DocumentsSettings
from app.modules.documents.repository import DocumentRepository
from app.modules.documents.service import DocumentService
from app.modules.documents.router import get_documents_router

from app.modules.storage.config import StorageSettings
from app.modules.storage.repository import StorageRepository
from app.modules.storage.service import StorageService
from app.modules.storage.router import get_storage_router

from app.modules.parser.config import ParserSettings
from app.modules.parser.repository import ParserRepository
from app.modules.parser.service import ParserService
from app.modules.parser.router import get_parser_router

from app.modules.ocr.config import OcrSettings
from app.modules.ocr.repository import OcrRepository
from app.modules.ocr.service import OcrService
from app.modules.ocr.router import get_ocr_router

from app.modules.slicer.config import SlicerSettings
from app.modules.slicer.repository import SlicerRepository
from app.modules.slicer.service import SlicerService
from app.modules.slicer.router import get_slicer_router

# Group 2 — Смысловое извлечение
from app.modules.term_normalization.config import TermNormalizationSettings
from app.modules.term_normalization.repository import TermDictionaryRepository
from app.modules.term_normalization.service import TermNormalizationService
from app.modules.term_normalization.router import get_term_normalization_router

from app.modules.entities.config import EntitiesSettings
from app.modules.entities.repository import EntitiesRepository
from app.modules.entities.service import EntitiesService
from app.modules.entities.router import get_entities_router

from app.modules.relations.config import RelationsSettings
from app.modules.relations.repository import RelationsRepository
from app.modules.relations.service import RelationsService
from app.modules.relations.router import get_relations_router

from app.modules.confidence.config import ConfidenceSettings
from app.modules.confidence.repository import ConfidenceRepository
from app.modules.confidence.service import ConfidenceService
from app.modules.confidence.router import get_confidence_router

# Group 3 — Проверка и экспертное подтверждение
from app.modules.validation.config import ValidationSettings
from app.modules.validation.repository import ValidationRepository
from app.modules.validation.service import ValidationService
from app.modules.validation.router import get_validation_router

from app.modules.contradictions.config import ContradictionsSettings
from app.modules.contradictions.repository import ContradictionsRepository
from app.modules.contradictions.service import ContradictionsService
from app.modules.contradictions.router import get_contradictions_router

from app.modules.fact_versioning.config import FactVersioningSettings
from app.modules.fact_versioning.repository import FactVersioningRepository
from app.modules.fact_versioning.service import FactVersioningService
from app.modules.fact_versioning.router import get_fact_versioning_router

from app.modules.expert_review.config import ExpertReviewSettings
from app.modules.expert_review.repository import ExpertReviewRepository
from app.modules.expert_review.service import ExpertReviewService
from app.modules.expert_review.router import get_expert_review_router

# Group 4 — Граф и поиск
from app.modules.graph.config import GraphSettings
from app.modules.graph.repository import GraphRepository
from app.modules.graph.service import GraphService
from app.modules.graph.router import get_graph_router

from app.modules.graph_query.config import GraphQuerySettings
from app.modules.graph_query.repository import GraphQueryRepository
from app.modules.graph_query.service import GraphQueryService
from app.modules.graph_query.router import get_graph_query_router

from app.modules.search.config import SearchSettings
from app.modules.search.repository import SearchRepository
from app.modules.search.service import SearchService
from app.modules.search.router import get_search_router

from app.modules.semantic_search.config import SemanticSearchSettings
from app.modules.semantic_search.repository import SemanticSearchRepository
from app.modules.semantic_search.service import SemanticSearchService
from app.modules.semantic_search.router import get_semantic_search_router

from app.modules.query_router.config import QueryRouterSettings
from app.modules.query_router.repository import QueryRouterRepository
from app.modules.query_router.service import QueryRouterService
from app.modules.query_router.router import get_query_router_router

# RAG Gap Checker
from app.modules.rag_gap_checker.config import GapCheckerSettings
from app.modules.rag_gap_checker.repository import GapCheckerRepository
from app.modules.rag_gap_checker.service import GapCheckerService
from app.modules.rag_gap_checker.router import get_gap_checker_router

from app.modules.entity_verifier.router import get_entity_verifier_router

from app.modules.graph_anomaly_resolver import graph_anomaly_router

from app.modules.rag_context.router import get_rag_context_router
from app.modules.rag_context.service import RAGContextService

from app.modules.dictionary.router import get_dictionary_router

from app.jobs.router import get_jobs_router
from app.jobs.store import JobStore


PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"


def _ensure_shared_storage_root() -> Path:
    """Make sure all modules share one storage root so the pipeline works end-to-end."""
    data_root = Path(os.getenv("MONOLITH_DATA_DIR", str(PROJECT_ROOT / "data"))).resolve()
    data_root.mkdir(parents=True, exist_ok=True)
    return data_root


def create_app() -> FastAPI:
    data_root = _ensure_shared_storage_root()

    # ===== Group 1: Фундамент документов =====
    documents_dir = data_root / "documents"
    documents_settings = DocumentsSettings(storage_dir=documents_dir)
    documents_repository = DocumentRepository(storage_dir=documents_settings.storage_dir)
    documents_service = DocumentService(repository=documents_repository, settings=documents_settings)

    storage_dir = data_root / "storage"
    storage_settings = StorageSettings(storage_dir=storage_dir)
    storage_repository = StorageRepository(storage_dir=storage_settings.storage_dir)
    storage_service = StorageService(repository=storage_repository, settings=storage_settings)

    parser_dir = data_root / "parser"
    parser_settings = ParserSettings(
        cache_dir=parser_dir,
        source_roots=[storage_settings.storage_dir, documents_settings.storage_dir],
    )
    parser_repository = ParserRepository(cache_dir=parser_settings.cache_dir)
    parser_service = ParserService(repository=parser_repository, settings=parser_settings)

    ocr_dir = data_root / "ocr"
    ocr_settings = OcrSettings(
        cache_dir=ocr_dir,
        source_roots=[parser_settings.cache_dir, storage_settings.storage_dir, documents_settings.storage_dir],
    )
    ocr_repository = OcrRepository(cache_dir=ocr_settings.cache_dir)
    ocr_service = OcrService(repository=ocr_repository, settings=ocr_settings)

    slicer_dir = data_root / "slicer"
    slicer_settings = SlicerSettings(
        cache_dir=slicer_dir,
        parser_roots=[parser_settings.cache_dir],
        ocr_roots=[ocr_settings.cache_dir],
    )
    slicer_repository = SlicerRepository(cache_dir=slicer_settings.cache_dir)
    slicer_service = SlicerService(repository=slicer_repository, settings=slicer_settings)

    # ===== Group 2: Смысловое извлечение =====
    term_norm_dir = data_root / "term_normalization"
    term_norm_dicts_dir = term_norm_dir / "dictionaries"
    term_norm_dicts_dir.mkdir(parents=True, exist_ok=True)
    term_norm_settings = TermNormalizationSettings(dictionaries_dir=term_norm_dicts_dir)
    term_norm_repository = TermDictionaryRepository(
        config_dir=term_norm_settings.dictionaries_dir,
        built_in_dir=term_norm_settings.built_in_data_dir,
    )
    term_norm_service = TermNormalizationService(repository=term_norm_repository, settings=term_norm_settings)

    entities_dir = data_root / "entities"
    entities_dicts_dir = entities_dir / "dictionaries"
    entities_dicts_dir.mkdir(parents=True, exist_ok=True)
    entities_settings = EntitiesSettings(
        cache_dir=entities_dir,
        dictionaries_dir=entities_dicts_dir,
    )
    entities_repository = EntitiesRepository(
        cache_dir=entities_settings.cache_dir,
        config_dir=entities_settings.dictionaries_dir,
        built_in_dir=entities_settings.built_in_data_dir,
    )
    entities_service = EntitiesService(repository=entities_repository, settings=entities_settings)

    relations_dir = data_root / "relations"
    relations_rules_dir = relations_dir / "rules"
    relations_rules_dir.mkdir(parents=True, exist_ok=True)
    relations_settings = RelationsSettings(
        cache_dir=relations_dir,
        rules_dir=relations_rules_dir,
    )
    relations_repository = RelationsRepository(
        cache_dir=relations_settings.cache_dir,
        config_dir=relations_settings.rules_dir,
        built_in_dir=relations_settings.built_in_rules_dir,
    )
    relations_service = RelationsService(repository=relations_repository, settings=relations_settings)

    confidence_dir = data_root / "confidence"
    confidence_settings = ConfidenceSettings(cache_dir=confidence_dir)
    confidence_repository = ConfidenceRepository(cache_dir=confidence_settings.cache_dir)
    confidence_service = ConfidenceService(repository=confidence_repository, settings=confidence_settings)

    # ===== Group 3: Проверка и экспертное подтверждение =====
    validation_dir = data_root / "validation"
    validation_settings = ValidationSettings(cache_dir=validation_dir)
    validation_repository = ValidationRepository(cache_dir=validation_settings.cache_dir)
    validation_service = ValidationService(repository=validation_repository, settings=validation_settings)

    contradictions_dir = data_root / "contradictions"
    contradictions_settings = ContradictionsSettings(cache_dir=contradictions_dir)
    contradictions_repository = ContradictionsRepository(cache_dir=contradictions_settings.cache_dir)
    contradictions_service = ContradictionsService(repository=contradictions_repository, settings=contradictions_settings)

    fact_versioning_dir = data_root / "fact_versioning"
    fact_versioning_settings = FactVersioningSettings(cache_dir=fact_versioning_dir)
    fact_versioning_repository = FactVersioningRepository(cache_dir=fact_versioning_settings.cache_dir)
    fact_versioning_service = FactVersioningService(repository=fact_versioning_repository, settings=fact_versioning_settings)

    expert_review_dir = data_root / "expert_review"
    expert_review_settings = ExpertReviewSettings(cache_dir=expert_review_dir)
    expert_review_repository = ExpertReviewRepository(cache_dir=expert_review_settings.cache_dir)
    expert_review_service = ExpertReviewService(repository=expert_review_repository, settings=expert_review_settings)

    # ===== Group 4: Граф и поиск =====
    graph_dir = data_root / "graph"
    graph_settings = GraphSettings(cache_dir=graph_dir)
    graph_repository = GraphRepository(cache_dir=graph_settings.cache_dir)
    graph_service = GraphService(repository=graph_repository, settings=graph_settings)

    # graph_query reads from graph's cache dir
    graph_query_dir = data_root / "graph_query"
    graph_query_settings = GraphQuerySettings(
        cache_dir=graph_query_dir,
        graph_cache_dir=graph_settings.cache_dir,
    )
    graph_query_repository = GraphQueryRepository(
        cache_dir=graph_query_settings.cache_dir,
        graph_cache_dir=graph_query_settings.graph_cache_dir,
    )
    graph_query_service = GraphQueryService(repository=graph_query_repository, settings=graph_query_settings)

    search_dir = data_root / "search"
    search_settings = SearchSettings(cache_dir=search_dir)
    search_repository = SearchRepository(cache_dir=search_settings.cache_dir)
    search_service = SearchService(repository=search_repository, settings=search_settings)

    semantic_search_dir = data_root / "semantic_search"
    semantic_search_settings = SemanticSearchSettings(cache_dir=semantic_search_dir)
    semantic_search_repository = SemanticSearchRepository(cache_dir=semantic_search_settings.cache_dir)
    semantic_search_service = SemanticSearchService(repository=semantic_search_repository, settings=semantic_search_settings)

    query_router_dir = data_root / "query_router"
    query_router_settings = QueryRouterSettings(cache_dir=query_router_dir)
    query_router_repository = QueryRouterRepository(cache_dir=query_router_settings.cache_dir)
    query_router_service = QueryRouterService(repository=query_router_repository, settings=query_router_settings)

    # RAG Gap Checker
    gap_checker_dir = data_root / "rag_gap_checker"
    gap_checker_settings = GapCheckerSettings(cache_dir=gap_checker_dir)
    gap_checker_repository = GapCheckerRepository(cache_dir=gap_checker_settings.cache_dir)
    gap_checker_service = GapCheckerService(repository=gap_checker_repository, settings=gap_checker_settings)

    # Unified services dict — the source of truth for dependency injection.
    services = {
        # Group 1
        "documents": documents_service,
        "storage": storage_service,
        "parser": parser_service,
        "ocr": ocr_service,
        "slicer": slicer_service,
        # Group 2
        "term_normalization": term_norm_service,
        "entities": entities_service,
        "relations": relations_service,
        "confidence": confidence_service,
        # Group 3
        "validation": validation_service,
        "contradictions": contradictions_service,
        "fact_versioning": fact_versioning_service,
        "expert_review": expert_review_service,
        # Group 4
        "graph": graph_service,
        "graph_query": graph_query_service,
        "search": search_service,
        "semantic_search": semantic_search_service,
        "query_router": query_router_service,
        # RAG Gap Checker
        "rag_gap_checker": gap_checker_service,
    }

    job_store = JobStore()

    # RAG Context service — unified single-call RAG context (replaces 6 separate chat calls)
    rag_context_service = RAGContextService(data_root=data_root)

    app = FastAPI(
        title="Научный клубок — Modular Monolith",
        description=(
            "Group 1 (Фундамент документов): documents → storage → parser → OCR → slicer.\n"
            "Group 2 (Смысловое извлечение): slices → term_normalization → entities → relations → confidence.\n"
            "Group 3 (Проверка знаний): validation → contradictions → fact_versioning → expert_review.\n"
            "Group 4 (Граф и поиск): graph → graph_query → search → semantic_search → query_router.\n"
            "Each module preserves the base contract: health / status / mock / run.\n"
            "Rules: only expert_review may set `green`; graph is read-only on statuses; query_router is rule-based."
        ),
        version="1.4.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Store services on app.state — both as dict (preferred) and as individual fields.
    app.state.services = services
    app.state.documents_service = documents_service
    app.state.storage_service = storage_service
    app.state.parser_service = parser_service
    app.state.ocr_service = ocr_service
    app.state.slicer_service = slicer_service
    app.state.term_normalization_service = term_norm_service
    app.state.entities_service = entities_service
    app.state.relations_service = relations_service
    app.state.confidence_service = confidence_service
    app.state.validation_service = validation_service
    app.state.contradictions_service = contradictions_service
    app.state.fact_versioning_service = fact_versioning_service
    app.state.expert_review_service = expert_review_service
    app.state.graph_service = graph_service
    app.state.graph_query_service = graph_query_service
    app.state.search_service = search_service
    app.state.semantic_search_service = semantic_search_service
    app.state.query_router_service = query_router_service
    app.state.rag_gap_checker_service = gap_checker_service
    app.state.rag_context_service = rag_context_service
    app.state.data_root = data_root
    app.state.job_store = job_store

    # Mount all routers.
    # Group 1
    app.include_router(get_documents_router())
    app.include_router(get_storage_router())
    app.include_router(get_parser_router())
    app.include_router(get_ocr_router())
    app.include_router(get_slicer_router())
    # Group 2
    app.include_router(get_term_normalization_router())
    app.include_router(get_entities_router())
    app.include_router(get_relations_router())
    app.include_router(get_confidence_router())
    # Group 3
    app.include_router(get_validation_router())
    app.include_router(get_contradictions_router())
    app.include_router(get_fact_versioning_router())
    app.include_router(get_expert_review_router())
    # Group 4
    app.include_router(get_graph_router())
    app.include_router(get_graph_query_router())
    app.include_router(get_search_router())
    app.include_router(get_semantic_search_router())
    app.include_router(get_query_router_router())
    # RAG Gap Checker
    app.include_router(get_gap_checker_router())
    # Entity Verifier (LLM-based)
    app.include_router(get_entity_verifier_router())
    app.include_router(graph_anomaly_router)
    # RAG Context (unified single-call context for chat)
    app.include_router(get_rag_context_router())
    # Dictionary (Wikidata-backed term dictionary)
    app.include_router(get_dictionary_router())
    # Jobs router
    app.include_router(get_jobs_router())

    # Wire RAGContextService dependency (uses app.state instance)
    from app.modules.rag_context.router import get_rag_context_router as _get_rag_router
    from app.modules.rag_context.service import RAGContextService as _RAGCtxSvc

    def _provide_rag_context_service() -> _RAGCtxSvc:  # type: ignore[name-defined]
        return rag_context_service

    app.dependency_overrides[_RAGCtxSvc] = _provide_rag_context_service

    @app.get("/health", tags=["system"])
    def system_health() -> dict:
        return {
            "status": "ok",
            "service": "nornikel_modular_monolith",
            "version": "1.4.0",
            "groups": [
                "1 — foundation of documents",
                "2 — semantic extraction",
                "3 — validation & expert review",
                "4 — graph & search",
            ],
            "modules": list(services.keys()),
            "data_root": str(data_root),
        }

    @app.get("/", tags=["system"])
    def root() -> dict:
        return {
            "service": "nornikel_modular_monolith",
            "version": "1.4.0",
            "docs": "/docs",
            "health": "/health",
            "frontend": "/frontend/pipeline_tester.html",
            "modules": {m: f"/api/v1/{m}" for m in services.keys()},
            "jobs": "/api/v1/jobs",
        }

    if FRONTEND_DIR.exists():
        app.mount("/frontend", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")

    return app


app = create_app()
