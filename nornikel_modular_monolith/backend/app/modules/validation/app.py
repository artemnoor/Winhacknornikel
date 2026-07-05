from __future__ import annotations

from fastapi import FastAPI

from .config import ValidationSettings
from .repository import ValidationRepository
from .router import get_validation_router
from .service import ValidationService


def create_validation_app(settings: ValidationSettings | None = None) -> FastAPI:
    settings = settings or ValidationSettings()
    repository = ValidationRepository(cache_dir=settings.cache_dir)
    service = ValidationService(repository=repository, settings=settings)

    app = FastAPI(title="Validation Module", version=settings.version)
    app.state.validation_service = service
    app.include_router(get_validation_router())
    return app
