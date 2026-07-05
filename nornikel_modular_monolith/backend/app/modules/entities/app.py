from __future__ import annotations

from fastapi import FastAPI

from .config import EntitiesSettings
from .repository import EntitiesRepository
from .router import get_entities_router
from .service import EntitiesService


def create_entities_app(settings: EntitiesSettings | None = None) -> FastAPI:
    settings = settings or EntitiesSettings()
    repository = EntitiesRepository(
        cache_dir=settings.cache_dir,
        config_dir=settings.dictionaries_dir,
        built_in_dir=settings.built_in_data_dir,
    )
    service = EntitiesService(repository=repository, settings=settings)

    app = FastAPI(title="Entities Module", version=settings.version)
    app.state.entities_service = service
    app.include_router(get_entities_router())
    return app

