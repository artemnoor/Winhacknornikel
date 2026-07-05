from __future__ import annotations

from fastapi import FastAPI

from .config import SlicerSettings
from .router import get_slicer_router


def create_slicer_app(settings: SlicerSettings | None = None) -> FastAPI:
    settings = settings or SlicerSettings()
    app = FastAPI(title="slicer module", version=settings.version)
    app.include_router(get_slicer_router())
    app.state.slicer_settings = settings
    return app
