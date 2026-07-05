from __future__ import annotations

from fastapi import FastAPI

from .config import SemanticSearchSettings
from .repository import SemanticSearchRepository
from .router import get_semantic_search_router
from .service import SemanticSearchService


def create_semantic_search_app(settings: SemanticSearchSettings | None = None) -> FastAPI:
    settings = settings or SemanticSearchSettings()
    repository = SemanticSearchRepository(cache_dir=settings.cache_dir)
    service = SemanticSearchService(repository=repository, settings=settings)

    app = FastAPI(title="Semantic Search Module", version=settings.version)
    app.state.semantic_search_service = service
    app.include_router(get_semantic_search_router())
    return app
