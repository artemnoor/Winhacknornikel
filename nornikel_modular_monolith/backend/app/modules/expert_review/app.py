from __future__ import annotations

from fastapi import FastAPI

from .config import ExpertReviewSettings
from .repository import ExpertReviewRepository
from .router import get_expert_review_router
from .service import ExpertReviewService


def create_expert_review_app(settings: ExpertReviewSettings | None = None) -> FastAPI:
    settings = settings or ExpertReviewSettings()
    repository = ExpertReviewRepository(cache_dir=settings.cache_dir)
    service = ExpertReviewService(repository=repository, settings=settings)

    app = FastAPI(title="Expert Review Module", version=settings.version)
    app.state.expert_review_service = service
    app.include_router(get_expert_review_router())
    return app
