from __future__ import annotations

from fastapi import FastAPI

from .config import StorageSettings
from .repository import StorageRepository
from .router import get_storage_router
from .service import StorageService


def create_storage_app(settings: StorageSettings | None = None) -> FastAPI:
    settings = settings or StorageSettings()
    repository = StorageRepository(storage_dir=settings.storage_dir)
    service = StorageService(repository=repository, settings=settings)

    app = FastAPI(title="Storage Module", version=settings.version)
    app.state.storage_service = service
    app.include_router(get_storage_router())
    return app

