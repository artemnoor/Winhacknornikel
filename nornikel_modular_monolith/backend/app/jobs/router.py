"""Router for the background jobs API.

  POST /api/v1/jobs            → start async pipeline run, returns job_id
  GET  /api/v1/jobs            → list all jobs
  GET  /api/v1/jobs/{job_id}   → poll job status + partial results
  DELETE /api/v1/jobs/{job_id} → cancel a running job
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, UploadFile, File, Form
from pydantic import BaseModel, Field

from app.modules._shared.response import ModuleResponse, build_response
from .store import JobStore
from .worker import start_pipeline_thread


class CreateJobRequest(BaseModel):
    """JSON-body variant of job creation (when caller already has bytes).
    For file uploads use the multipart POST /api/v1/jobs/upload endpoint.
    """
    kind: str = "pipeline"
    document_id: str | None = None
    artifact_id: str | None = None
    ocr_options: dict[str, object] = Field(default_factory=dict)
    max_pages: int | None = None
    # === Fast mode (default: True) ===
    # When True, the pipeline:
    #   - skips OCR when the parser already extracted enough text
    #   - skips image analysis (VLM calls) — they're slow and rarely needed
    #   - reduces entity_verifier max_entities from 15 → 5
    #   - skips per-item fact_versioning LLM calls (just stores snapshots)
    #   - skips expert_review auto-submit (queue is built lazily on demand)
    #   - runs graph_query + search + semantic_search + query_router in parallel
    # Quality is preserved because entities + relations + contradictions + graph
    # all still run; only optional LLM-heavy verifications are skipped.
    fast_mode: bool = True


def get_jobs_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])

    @router.post("", response_model=ModuleResponse, status_code=201)
    async def create_job(
        request: Request,
        payload: CreateJobRequest,
    ):
        """Start a background pipeline job from an existing document_id.

        For new file uploads use POST /api/v1/jobs/upload (multipart) instead.
        """
        store: JobStore = request.app.state.job_store
        services = request.app.state.services

        if not payload.document_id:
            raise HTTPException(
                status_code=400,
                detail="document_id is required for /api/v1/jobs (use /api/v1/jobs/upload for new files)",
            )

        # Verify document exists.
        try:
            doc = services["documents"].get_document(payload.document_id)
        except Exception:
            raise HTTPException(
                status_code=404,
                detail=f"Document '{payload.document_id}' not found",
            )

        # Read bytes from documents repository.
        file_bytes = services["documents"].repository.load_content(payload.document_id)
        if file_bytes is None:
            raise HTTPException(
                status_code=404,
                detail=f"Document '{payload.document_id}' has no stored content",
            )

        record = store.create(kind=payload.kind)
        start_pipeline_thread(
            record,
            documents_service=services["documents"],
            storage_service=services["storage"],
            parser_service=services["parser"],
            ocr_service=services["ocr"],
            slicer_service=services["slicer"],
            term_normalization_service=services["term_normalization"],
            entities_service=services["entities"],
            relations_service=services["relations"],
            confidence_service=services["confidence"],
            validation_service=services["validation"],
            contradictions_service=services["contradictions"],
            fact_versioning_service=services["fact_versioning"],
            expert_review_service=services["expert_review"],
            graph_service=services["graph"],
            graph_query_service=services["graph_query"],
            search_service=services["search"],
            semantic_search_service=services["semantic_search"],
            query_router_service=services["query_router"],
            file_bytes=file_bytes,
            filename=doc.filename,
            content_type=doc.content_type,
            ocr_options=payload.ocr_options,
            max_pages=payload.max_pages,
            fast_mode=payload.fast_mode,
        )
        return build_response(
            status="ok",
            module="jobs",
            data={"job_id": record.job_id, "status": record.status, "kind": record.kind},
        )

    @router.post("/upload", response_model=ModuleResponse, status_code=201)
    async def create_job_upload(
        request: Request,
        file: UploadFile = File(...),
        ocr_options_json: str = Form(default="{}"),
        max_pages: int = Form(default=0),
        fast_mode: bool = Form(default=True),
    ):
        """Start a background pipeline job by uploading a new file."""
        import json
        try:
            ocr_options = json.loads(ocr_options_json) if ocr_options_json else {}
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="ocr_options_json must be valid JSON") from exc

        store: JobStore = request.app.state.job_store
        services = request.app.state.services

        content = await file.read()
        record = store.create(kind="pipeline")
        start_pipeline_thread(
            record,
            documents_service=services["documents"],
            storage_service=services["storage"],
            parser_service=services["parser"],
            ocr_service=services["ocr"],
            slicer_service=services["slicer"],
            term_normalization_service=services["term_normalization"],
            entities_service=services["entities"],
            relations_service=services["relations"],
            confidence_service=services["confidence"],
            validation_service=services["validation"],
            contradictions_service=services["contradictions"],
            fact_versioning_service=services["fact_versioning"],
            expert_review_service=services["expert_review"],
            graph_service=services["graph"],
            graph_query_service=services["graph_query"],
            search_service=services["search"],
            semantic_search_service=services["semantic_search"],
            query_router_service=services["query_router"],
            file_bytes=content,
            filename=file.filename or "uploaded-document",
            content_type=file.content_type,
            ocr_options=ocr_options,
            max_pages=max_pages if max_pages > 0 else None,
            fast_mode=fast_mode,
        )
        return build_response(
            status="ok",
            module="jobs",
            data={"job_id": record.job_id, "status": record.status, "kind": record.kind},
        )

    @router.get("", response_model=ModuleResponse)
    def list_jobs(request: Request):
        store: JobStore = request.app.state.job_store
        records = store.list()
        return build_response(
            status="ok",
            module="jobs",
            data={
                "count": len(records),
                "items": [r.to_dict() for r in records[:50]],
            },
        )

    @router.get("/{job_id}", response_model=ModuleResponse)
    def get_job(job_id: str, request: Request):
        store: JobStore = request.app.state.job_store
        record = store.get(job_id)
        if record is None:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
        return build_response(
            status=record.status,
            module="jobs",
            data=record.to_dict(),
        )

    @router.delete("/{job_id}", response_model=ModuleResponse)
    def cancel_job(job_id: str, request: Request):
        store: JobStore = request.app.state.job_store
        ok = store.cancel(job_id)
        if not ok:
            raise HTTPException(
                status_code=404,
                detail=f"Job '{job_id}' not found or already finished",
            )
        return build_response(
            status="cancelled",
            module="jobs",
            data={"job_id": job_id, "cancelled": True},
        )

    return router
