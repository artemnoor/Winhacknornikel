from __future__ import annotations

from fastapi import FastAPI

from .config import DocumentsSettings
from .repository import DocumentRepository
from .router import get_documents_router
from .service import DocumentService


def create_documents_app(settings: DocumentsSettings | None = None) -> FastAPI:
    settings = settings or DocumentsSettings()
    repository = DocumentRepository(storage_dir=settings.storage_dir)
    service = DocumentService(repository=repository, settings=settings)

    app = FastAPI(title="Documents Module", version=settings.version)
    app.state.documents_service = service
    app.include_router(get_documents_router())
    return app

