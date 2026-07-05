from __future__ import annotations

from fastapi import FastAPI

from .config import GraphSettings
from .repository import GraphRepository
from .router import get_graph_router
from .service import GraphService


def create_graph_app(settings: GraphSettings | None = None) -> FastAPI:
    settings = settings or GraphSettings()
    repository = GraphRepository(cache_dir=settings.cache_dir)
    service = GraphService(repository=repository, settings=settings)

    app = FastAPI(title="Graph Module", version=settings.version)
    app.state.graph_service = service
    app.include_router(get_graph_router())
    return app
