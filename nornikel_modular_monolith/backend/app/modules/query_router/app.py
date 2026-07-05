from __future__ import annotations

from fastapi import FastAPI

from .config import QueryRouterSettings
from .repository import QueryRouterRepository
from .router import get_query_router_router
from .service import QueryRouterService


def create_query_router_app(settings: QueryRouterSettings | None = None) -> FastAPI:
    settings = settings or QueryRouterSettings()
    repository = QueryRouterRepository(cache_dir=settings.cache_dir)
    service = QueryRouterService(repository=repository, settings=settings)

    app = FastAPI(title="Query Router Module", version=settings.version)
    app.state.query_router_service = service
    app.include_router(get_query_router_router())
    return app
