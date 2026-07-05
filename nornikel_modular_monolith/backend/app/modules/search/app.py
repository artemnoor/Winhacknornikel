from __future__ import annotations

from fastapi import FastAPI

from .config import SearchSettings
from .repository import SearchRepository
from .router import get_search_router
from .service import SearchService


def create_search_app(settings: SearchSettings | None = None) -> FastAPI:
    settings = settings or SearchSettings()
    repository = SearchRepository(cache_dir=settings.cache_dir)
    service = SearchService(repository=repository, settings=settings)

    app = FastAPI(title="Search Module", version=settings.version)
    app.state.search_service = service
    app.include_router(get_search_router())
    return app
