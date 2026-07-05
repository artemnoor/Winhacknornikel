from __future__ import annotations

from fastapi import FastAPI

from .config import GraphQuerySettings
from .repository import GraphQueryRepository
from .router import get_graph_query_router
from .service import GraphQueryService


def create_graph_query_app(settings: GraphQuerySettings | None = None) -> FastAPI:
    settings = settings or GraphQuerySettings()
    repository = GraphQueryRepository(cache_dir=settings.cache_dir, graph_cache_dir=settings.graph_cache_dir)
    service = GraphQueryService(repository=repository, settings=settings)

    app = FastAPI(title="Graph Query Module", version=settings.version)
    app.state.graph_query_service = service
    app.include_router(get_graph_query_router())
    return app
