from __future__ import annotations

from fastapi import FastAPI

from .config import ConfidenceSettings
from .repository import ConfidenceRepository
from .router import get_confidence_router
from .service import ConfidenceService


def create_confidence_app(settings: ConfidenceSettings | None = None) -> FastAPI:
    settings = settings or ConfidenceSettings()
    repository = ConfidenceRepository(cache_dir=settings.cache_dir)
    service = ConfidenceService(repository=repository, settings=settings)

    app = FastAPI(title="Confidence Module", version=settings.version)
    app.state.confidence_service = service
    app.include_router(get_confidence_router())
    return app

