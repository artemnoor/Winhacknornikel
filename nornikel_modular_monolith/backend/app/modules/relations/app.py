from __future__ import annotations

from fastapi import FastAPI

from .config import RelationsSettings
from .repository import RelationsRepository
from .router import get_relations_router
from .service import RelationsService


def create_relations_app(settings: RelationsSettings | None = None) -> FastAPI:
    settings = settings or RelationsSettings()
    repository = RelationsRepository(cache_dir=settings.cache_dir, config_dir=settings.rules_dir, built_in_dir=settings.built_in_rules_dir)
    service = RelationsService(repository=repository, settings=settings)

    app = FastAPI(title="Relations Module", version=settings.version)
    app.state.relations_service = service
    app.include_router(get_relations_router())
    return app

