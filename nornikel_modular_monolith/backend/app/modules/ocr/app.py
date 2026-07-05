from __future__ import annotations

from fastapi import FastAPI

from .config import OcrSettings
from .repository import OcrRepository
from .router import get_ocr_router
from .service import OcrService


def create_ocr_app(settings: OcrSettings | None = None) -> FastAPI:
    settings = settings or OcrSettings()
    repository = OcrRepository(cache_dir=settings.cache_dir)
    service = OcrService(repository=repository, settings=settings)

    app = FastAPI(title="OCR Module", version=settings.version)
    app.state.ocr_service = service
    app.include_router(get_ocr_router())
    return app

