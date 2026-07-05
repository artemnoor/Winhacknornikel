from __future__ import annotations

from fastapi import FastAPI

from .config import ContradictionsSettings
from .repository import ContradictionsRepository
from .router import get_contradictions_router
from .service import ContradictionsService


def create_contradictions_app(settings: ContradictionsSettings | None = None) -> FastAPI:
    settings = settings or ContradictionsSettings()
    repository = ContradictionsRepository(cache_dir=settings.cache_dir)
    service = ContradictionsService(repository=repository, settings=settings)

    app = FastAPI(title="Contradictions Module", version=settings.version)
    app.state.contradictions_service = service
    app.include_router(get_contradictions_router())
    return app
