from __future__ import annotations

from fastapi import FastAPI

from .config import ParserSettings
from .repository import ParserRepository
from .router import get_parser_router
from .service import ParserService


def create_parser_app(settings: ParserSettings | None = None) -> FastAPI:
    settings = settings or ParserSettings()
    repository = ParserRepository(cache_dir=settings.cache_dir)
    service = ParserService(repository=repository, settings=settings)

    app = FastAPI(title="Parser Module", version=settings.version)
    app.state.parser_service = service
    app.include_router(get_parser_router())
    return app

