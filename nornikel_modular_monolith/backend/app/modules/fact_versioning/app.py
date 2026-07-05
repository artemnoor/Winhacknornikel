from __future__ import annotations

from fastapi import FastAPI

from .config import FactVersioningSettings
from .repository import FactVersioningRepository
from .router import get_fact_versioning_router
from .service import FactVersioningService


def create_fact_versioning_app(settings: FactVersioningSettings | None = None) -> FastAPI:
    settings = settings or FactVersioningSettings()
    repository = FactVersioningRepository(cache_dir=settings.cache_dir)
    service = FactVersioningService(repository=repository, settings=settings)

    app = FastAPI(title="Fact Versioning Module", version=settings.version)
    app.state.fact_versioning_service = service
    app.include_router(get_fact_versioning_router())
    return app
