from __future__ import annotations

import json
import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from app.modules._shared.cache import StatusCache

from .dependencies import get_documents_service
from .repository import DocumentNotFoundError
from .response import ModuleResponse
from .schemas import DocumentRunRequest
from .service import DocumentService


_status_cache = StatusCache(ttl_seconds=5.0)

def get_documents_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/documents", tags=["documents"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: DocumentService = Depends(get_documents_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status_endpoint(service: DocumentService = Depends(get_documents_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("documents", service.status)

    @router.get("/mock", response_model=ModuleResponse)
    def mock_endpoint(service: DocumentService = Depends(get_documents_service)) -> ModuleResponse:
        return service.mock()

    @router.post("/run", response_model=ModuleResponse)
    def run_endpoint(
        payload: DocumentRunRequest,
        service: DocumentService = Depends(get_documents_service),
    ) -> ModuleResponse:
        return service.run(payload)

    @router.post("/upload", response_model=ModuleResponse, status_code=status.HTTP_201_CREATED)
    async def upload_endpoint(
        file: UploadFile = File(...),
        request_id: str | None = Form(default=None),
        metadata_json: str = Form(default="{}"),
        options_json: str = Form(default="{}"),
        service: DocumentService = Depends(get_documents_service),
    ) -> ModuleResponse:
        try:
            metadata = json.loads(metadata_json) if metadata_json else {}
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="metadata_json must be valid JSON") from exc

        try:
            options_payload = json.loads(options_json) if options_json else {}
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="options_json must be valid JSON") from exc

        from .schemas import DocumentOptions

        options = DocumentOptions.model_validate(options_payload)
        content = await file.read()
        return service.upload(
            filename=file.filename or "uploaded-document",
            content=content,
            request_id=request_id,
            content_type=file.content_type,
            metadata=metadata,
            options=options,
        )

    @router.get("", response_model=ModuleResponse)
    def list_endpoint(service: DocumentService = Depends(get_documents_service)) -> ModuleResponse:
        return service.list_payload()

    @router.get("/{document_id}", response_model=ModuleResponse)
    def detail_endpoint(
        document_id: str,
        service: DocumentService = Depends(get_documents_service),
    ) -> ModuleResponse:
        try:
            return service.detail_payload(document_id)
        except DocumentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Document '{document_id}' was not found.") from exc

    @router.get("/{document_id}/status", response_model=ModuleResponse)
    def document_status_endpoint(
        document_id: str,
        service: DocumentService = Depends(get_documents_service),
    ) -> ModuleResponse:
        try:
            return service.get_document_status(document_id)
        except DocumentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Document '{document_id}' was not found.") from exc

    @router.delete("/{document_id}", response_model=ModuleResponse)
    def delete_endpoint(document_id: str, service: DocumentService = Depends(get_documents_service)) -> ModuleResponse:
        """Delete document + ALL associated data across modules."""
        _DATA_ROOT = Path("/home/z/my-project/nornikel_modular_monolith/data")
        _PER_DOC_DIRS = ["documents", "storage", "parser", "slicer", "entities", "relations",
                         "confidence", "validation", "contradictions", "expert_review", "graph"]
        deleted = []
        for d in _PER_DOC_DIRS:
            p = _DATA_ROOT / d / document_id
            if p.exists():
                shutil.rmtree(p)
                deleted.append(d)
        # Clean slice indices
        for d in ["slicer", "entities", "relations", "contradictions", "validation", "confidence"]:
            idx = _DATA_ROOT / d / "slice_index.json"
            if idx.exists():
                try:
                    data = json.loads(idx.read_text(encoding="utf-8"))
                    cleaned = {k: v for k, v in data.items() if v != document_id}
                    idx.write_text(json.dumps(cleaned, ensure_ascii=False), encoding="utf-8")
                except Exception:
                    pass
        return ModuleResponse(
            status="ok", module="documents", version="1.0.0",
            data={"document_id": document_id, "deleted": True, "deleted_dirs": deleted, "count": len(deleted)},
            warnings=[], errors=[], debug={}, confidence=None,
        )

    @router.get("/unified/graph", response_model=ModuleResponse)
    def unified_graph_endpoint(service: DocumentService = Depends(get_documents_service)) -> ModuleResponse:
        """Build unified graph from ALL documents — normalizes entities across sources."""
        _DATA_ROOT = Path("/home/z/my-project/nornikel_modular_monolith/data")
        docs = service.list_payload().data.get("items", [])
        entity_by_key: dict[str, dict] = {}
        all_relations: list[dict] = []
        doc_count = 0

        for doc in docs:
            doc_id = doc.get("document_id", "")
            ent_file = _DATA_ROOT / "entities" / doc_id / "entities.json"
            if ent_file.exists():
                try:
                    for e in json.loads(ent_file.read_text(encoding="utf-8")).get("items", []):
                        norm = (e.get("normalized_text") or e.get("raw_text", "")).lower().strip()
                        etype = e.get("entity_type", "Unknown")
                        key = f"{norm}|{etype}"
                        if key not in entity_by_key:
                            m = dict(e)
                            m["source_documents"] = [doc_id]
                            m["occurrence_count"] = 1
                            entity_by_key[key] = m
                        else:
                            ex = entity_by_key[key]
                            ex["occurrence_count"] = ex.get("occurrence_count", 1) + 1
                            if doc_id not in ex.get("source_documents", []):
                                ex["source_documents"].append(doc_id)
                    doc_count += 1
                except Exception:
                    pass
            rel_file = _DATA_ROOT / "relations" / doc_id / "relations.json"
            if rel_file.exists():
                try:
                    for r in json.loads(rel_file.read_text(encoding="utf-8")).get("items", []):
                        r["_source_document"] = doc_id
                        all_relations.append(r)
                except Exception:
                    pass

        nodes = [{"node_id": e.get("entity_id", k), "label": e.get("raw_text", ""),
                   "type": e.get("entity_type", "Unknown"), "normalized_text": e.get("normalized_text", ""),
                   "confidence": e.get("confidence", 0), "status": e.get("status", "candidate"),
                   "source_documents": e.get("source_documents", []),
                   "occurrence_count": e.get("occurrence_count", 1),
                   "canonical_id": e.get("canonical_id")}
                  for k, e in entity_by_key.items()]

        edges_seen: set[str] = set()
        edges = []
        for r in all_relations:
            sn = (r.get("source_entity", {}).get("normalized_text") or "").lower().strip()
            tn = (r.get("target_entity", {}).get("normalized_text") or "").lower().strip()
            st = r.get("source_entity", {}).get("entity_type", "")
            tt = r.get("target_entity", {}).get("entity_type", "")
            rt = r.get("relation_type", "")
            ek = f"{sn}|{st}|{rt}|{tn}|{tt}"
            if ek in edges_seen:
                continue
            edges_seen.add(ek)
            edges.append({"source_label": r.get("source_entity", {}).get("raw_text", ""),
                          "target_label": r.get("target_entity", {}).get("raw_text", ""),
                          "source_type": st, "target_type": tt, "relation_type": rt,
                          "confidence": r.get("confidence", 0), "source_document": r.get("_source_document", "")})

        return ModuleResponse(
            status="ok", module="documents", version="1.0.0",
            data={"documents_merged": doc_count, "total_nodes": len(nodes),
                  "total_edges": len(edges),
                  "cross_document_entities": sum(1 for n in nodes if len(n.get("source_documents", [])) > 1),
                  "nodes": nodes[:200], "edges": edges[:200]},
            warnings=[], errors=[], debug={}, confidence=None,
        )

    return router
