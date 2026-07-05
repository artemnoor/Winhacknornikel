from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from app.modules._shared.cache import StatusCache

from .dependencies import get_entities_service
from .repository import EntitiesDocumentNotFoundError, EntitiesSliceNotFoundError
from .response import ModuleResponse
from .schemas import EntitiesRunRequest, ExtractFromSlicesRequest, ExtractFromTextRequest
from .service import EntitiesService


_status_cache = StatusCache(ttl_seconds=5.0)

def get_entities_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/entities", tags=["entities"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: EntitiesService = Depends(get_entities_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status_endpoint(service: EntitiesService = Depends(get_entities_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("entities", service.status)

    @router.get("/mock", response_model=ModuleResponse)
    def mock_endpoint(service: EntitiesService = Depends(get_entities_service)) -> ModuleResponse:
        return service.mock()

    @router.post("/run", response_model=ModuleResponse)
    def run_endpoint(
        payload: EntitiesRunRequest,
        service: EntitiesService = Depends(get_entities_service),
    ) -> ModuleResponse:
        return service.run(payload)

    @router.post("/extract-from-text", response_model=ModuleResponse)
    def extract_from_text_endpoint(
        payload: ExtractFromTextRequest,
        service: EntitiesService = Depends(get_entities_service),
    ) -> ModuleResponse:
        return service.extract_from_text(payload)

    @router.post("/extract-from-slices", response_model=ModuleResponse)
    def extract_from_slices_endpoint(
        payload: ExtractFromSlicesRequest,
        service: EntitiesService = Depends(get_entities_service),
    ) -> ModuleResponse:
        return service.extract_from_slices(payload)

    @router.get("/documents/{document_id}", response_model=ModuleResponse)
    def document_endpoint(
        document_id: str,
        service: EntitiesService = Depends(get_entities_service),
    ) -> ModuleResponse:
        try:
            return service.get_document(document_id)
        except (EntitiesDocumentNotFoundError, KeyError):
            # KeyError is raised by service.get_document when the file does not
            # exist (e.g. 0 items for this document). Return empty items so the
            # frontend can handle it gracefully instead of getting a 500 error.
            return ModuleResponse(
                status="ok",
                module="entities",
                version="1.0.0",
                data={"document_id": document_id, "items": [], "item_count": 0, "message": "No entities found for this document"},
            )

    @router.get("/slices/{slice_id}", response_model=ModuleResponse)
    def slice_endpoint(
        slice_id: str,
        service: EntitiesService = Depends(get_entities_service),
    ) -> ModuleResponse:
        try:
            return service.get_slice(slice_id)
        except EntitiesSliceNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Slice '{slice_id}' was not found.") from exc

    @router.patch("/documents/{document_id}/entities/{entity_id}/reclassify")
    def reclassify_entity(
        document_id: str,
        entity_id: str,
        payload: dict,
        service: EntitiesService = Depends(get_entities_service),
    ) -> ModuleResponse:
        """Change an entity's type. After change, the system recalculates relations."""
        new_type = payload.get("entity_type")
        if not new_type:
            raise HTTPException(status_code=400, detail="entity_type is required")

        try:
            record = service.repository.get_document(document_id)
        except Exception as exc:
            raise HTTPException(status_code=404, detail=f"Document '{document_id}' not found") from exc

        # Find and update the entity
        updated = False
        for item in record.items:
            if item.entity_id == entity_id:
                item.entity_type = new_type
                item.confidence_reason = f"User reclassified to {new_type}"
                item.extraction_method = "user_edit"
                updated = True
                break

        if not updated:
            raise HTTPException(status_code=404, detail=f"Entity '{entity_id}' not found")

        # Save updated record
        service.repository.save(record)

        return ModuleResponse(
            status="ok",
            module="entities",
            version="1.0.0",
            data={"entity_id": entity_id, "new_type": new_type, "message": "Entity reclassified. Run pipeline to recalculate relations."},
        )

    @router.post("/documents/{document_id}/entities/add")
    def add_entity(
        document_id: str,
        payload: dict,
        service: EntitiesService = Depends(get_entities_service),
    ) -> ModuleResponse:
        """Add a new entity manually (from text selection in the UI)."""
        raw_text = payload.get("raw_text", "").strip()
        entity_type = payload.get("entity_type", "Unknown")
        slice_id = payload.get("slice_id")
        page = payload.get("page", 1)
        start_char = payload.get("start_char", 0)
        end_char = payload.get("end_char", 0)

        if not raw_text:
            raise HTTPException(status_code=400, detail="raw_text is required")

        try:
            record = service.repository.get_document(document_id)
        except Exception as exc:
            raise HTTPException(status_code=404, detail=f"Document '{document_id}' not found") from exc

        from uuid import uuid4
        from app.modules.entities.schemas import EntityItem, EntityStatus, EntityExtractionMethod
        new_entity = EntityItem(
            entity_id=f"user-ent-{uuid4().hex[:24]}",
            entity_type=entity_type,
            status=EntityStatus.confirmed,
            raw_text=raw_text,
            normalized_text=raw_text.lower().strip(),
            canonical_id=None,
            confidence=1.0,
            confidence_reason="User-added entity",
            extraction_method=EntityExtractionMethod.dictionary,  # closest to "user"
            source_document_id=document_id,
            slice_id=slice_id,
            page=page,
            text_span=raw_text,
            start_char=start_char,
            end_char=end_char if end_char > start_char else start_char + len(raw_text),
            matched_rule="user_add",
        )
        record.items.append(new_entity)
        record.entity_count = len(record.items)
        service.repository.save(record)

        return ModuleResponse(
            status="ok",
            module="entities",
            version="1.0.0",
            data={"entity_id": new_entity.entity_id, "raw_text": raw_text, "entity_type": entity_type, "message": "Entity added. Run pipeline to recalculate relations."},
        )

    @router.delete("/documents/{document_id}/entities/{entity_id}")
    def delete_entity(
        document_id: str,
        entity_id: str,
        service: EntitiesService = Depends(get_entities_service),
    ) -> ModuleResponse:
        """Remove an entity (user un-highlighted it)."""
        try:
            record = service.repository.get_document(document_id)
        except Exception as exc:
            raise HTTPException(status_code=404, detail=f"Document '{document_id}' not found") from exc

        before = len(record.items)
        record.items = [item for item in record.items if item.entity_id != entity_id]
        after = len(record.items)
        if after == before:
            raise HTTPException(status_code=404, detail=f"Entity '{entity_id}' not found")

        record.entity_count = after
        service.repository.save(record)

        return ModuleResponse(
            status="ok",
            module="entities",
            version="1.0.0",
            data={"entity_id": entity_id, "deleted": True, "remaining_count": after},
        )

    return router

