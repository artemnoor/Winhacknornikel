from __future__ import annotations

import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from app.modules._shared.cache import StatusCache

from .dependencies import get_storage_service
from .repository import StorageArtifactNotFoundError
from .response import ModuleResponse
from .schemas import StorageOptions, StorageRunRequest
from .service import StorageService


_status_cache = StatusCache(ttl_seconds=5.0)

def get_storage_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/storage", tags=["storage"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: StorageService = Depends(get_storage_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status_endpoint(service: StorageService = Depends(get_storage_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("storage", service.status)

    @router.get("/mock", response_model=ModuleResponse)
    def mock_endpoint(service: StorageService = Depends(get_storage_service)) -> ModuleResponse:
        return service.mock()

    @router.post("/run", response_model=ModuleResponse)
    def run_endpoint(
        payload: StorageRunRequest,
        service: StorageService = Depends(get_storage_service),
    ) -> ModuleResponse:
        return service.run(payload)

    @router.post("/upload", response_model=ModuleResponse, status_code=status.HTTP_201_CREATED)
    async def upload_endpoint(
        file: UploadFile = File(...),
        request_id: str | None = Form(default=None),
        document_id: str | None = Form(default=None),
        metadata_json: str = Form(default="{}"),
        options_json: str = Form(default="{}"),
        service: StorageService = Depends(get_storage_service),
    ) -> ModuleResponse:
        try:
            metadata = json.loads(metadata_json) if metadata_json else {}
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="metadata_json must be valid JSON") from exc

        try:
            options_payload = json.loads(options_json) if options_json else {}
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="options_json must be valid JSON") from exc

        options = StorageOptions.model_validate(options_payload)
        content = await file.read()
        return service.upload(
            filename=file.filename or "uploaded-artifact",
            content=content,
            request_id=request_id,
            document_id=document_id,
            content_type=file.content_type,
            metadata=metadata,
            options=options,
        )

    @router.get("/artifacts", response_model=ModuleResponse)
    def list_endpoint(
        document_id: str | None = None,
        service: StorageService = Depends(get_storage_service),
    ) -> ModuleResponse:
        return service.list_payload(document_id=document_id)

    @router.get("/artifacts/{artifact_id}", response_model=ModuleResponse)
    def detail_endpoint(
        artifact_id: str,
        service: StorageService = Depends(get_storage_service),
    ) -> ModuleResponse:
        try:
            return service.detail_payload(artifact_id)
        except StorageArtifactNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Artifact '{artifact_id}' was not found.") from exc

    @router.get("/artifacts/{artifact_id}/download")
    def download_endpoint(
        artifact_id: str,
        service: StorageService = Depends(get_storage_service),
    ):
        """Stream artifact content as a chunked response.

        Previously this used FileResponse which loads the entire file into memory.
        For large artifacts (PDF scans, multi-MB DOCX) that causes memory spikes.
        StreamingResponse with a generator yields 1MB chunks — constant memory
        regardless of file size.
        """
        path = service.download_path(artifact_id)
        if not path.exists():
            raise HTTPException(status_code=404, detail=f"Artifact '{artifact_id}' content was not found.")
        artifact = service.get_artifact(artifact_id)

        def chunk_iter(chunk_size: int = 1024 * 1024):
            with path.open("rb") as handle:
                while True:
                    chunk = handle.read(chunk_size)
                    if not chunk:
                        break
                    yield chunk

        from fastapi.responses import StreamingResponse

        return StreamingResponse(
            chunk_iter(),
            media_type=artifact.content_type or "application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="{artifact.filename}"',
                "Content-Length": str(path.stat().st_size),
            },
        )

    return router

