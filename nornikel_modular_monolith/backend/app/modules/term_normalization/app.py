from __future__ import annotations

from fastapi import FastAPI

from .config import TermNormalizationSettings
from .repository import TermDictionaryRepository
from .router import get_term_normalization_router
from .service import TermNormalizationService


def create_term_normalization_app(settings: TermNormalizationSettings | None = None) -> FastAPI:
    settings = settings or TermNormalizationSettings()
    repository = TermDictionaryRepository(config_dir=settings.dictionaries_dir, built_in_dir=settings.built_in_data_dir)
    service = TermNormalizationService(repository=repository, settings=settings)

    app = FastAPI(title="Term Normalization Module", version=settings.version)
    app.state.term_normalization_service = service
    app.include_router(get_term_normalization_router())
    return app
