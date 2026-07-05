from __future__ import annotations

import base64
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import DocumentsSettings
from .repository import DocumentNotFoundError, DocumentRepository
from .response import ModuleResponse, build_response
from .schemas import (
    DocumentListItem,
    DocumentMockData,
    DocumentOptions,
    DocumentRecord,
    DocumentRunData,
    DocumentRunRequest,
    DocumentStatusData,
    DocumentsStatusData,
    DocumentLifecycleStatus,
)


class DocumentService:
    def __init__(
        self,
        repository: DocumentRepository,
        settings: DocumentsSettings | None = None,
    ) -> None:
        self.repository = repository
        self.settings = settings or DocumentsSettings()

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "module": self.settings.module_name,
                "healthy": True,
                "mode": "real" if self.settings.use_real_documents else "mock",
            },
        )

    def status(self) -> ModuleResponse:
        records = self.repository.list()
        last_document = self._to_list_item(records[0]) if records else None
        return build_response(
            status="ok",
            version=self.settings.version,
            data=DocumentsStatusData(
                mode="real" if self.settings.use_real_documents else "mock",
                storage_dir=str(self.repository.storage_dir),
                documents_count=len(records),
                dependencies=["fastapi", "pydantic", "python-multipart", "pytest"],
                last_document=last_document,
            ).model_dump(mode="json"),
            debug={
                "repository": self.repository.__class__.__name__,
            },
        )

    def mock(self) -> ModuleResponse:
        return build_response(
            status="mock",
            version=self.settings.version,
            data=DocumentMockData(
                example={
                    "document_id": "mock-document-id",
                    "filename": "mock-report.pdf",
                    "status": "uploaded",
                }
            ).model_dump(mode="json"),
            debug={"mode": "demo"},
        )

    def create_document(
        self,
        filename: str,
        content: bytes,
        *,
        request_id: str | None = None,
        content_type: str | None = None,
        metadata: dict[str, Any] | None = None,
        options: DocumentOptions | None = None,
    ) -> DocumentRecord:
        options = options or DocumentOptions()
        normalized_filename = self._normalize_filename(filename) if options.normalize_filename else filename
        checksum = self.repository.checksum(content)
        now = datetime.now(timezone.utc)
        record = DocumentRecord(
            filename=normalized_filename,
            content_type=content_type,
            size_bytes=len(content),
            checksum_sha256=checksum,
            status=DocumentLifecycleStatus.uploaded,
            request_id=request_id,
            metadata=metadata or {},
            created_at=now,
            updated_at=now,
        )
        if options.persist_metadata or options.persist_content:
            self.repository.save(
                record,
                content,
                persist_content=options.persist_content,
                persist_metadata=options.persist_metadata,
            )
        return record

    def get_document(self, document_id: str) -> DocumentRecord:
        return self.repository.get(document_id)

    def list_documents(self) -> list[DocumentRecord]:
        return self.repository.list()

    def get_document_status(self, document_id: str) -> ModuleResponse:
        document = self.repository.get(document_id)
        return build_response(
            status="ok",
            version=self.settings.version,
            data=DocumentStatusData(
                document_id=document.document_id,
                status=document.status,
                filename=document.filename,
                size_bytes=document.size_bytes,
                checksum_sha256=document.checksum_sha256,
                request_id=document.request_id,
                metadata=document.metadata,
            ).model_dump(mode="json"),
        )

    def run(self, payload: DocumentRunRequest) -> ModuleResponse:
        if payload.document_id:
            try:
                document = self.repository.get(payload.document_id)
            except DocumentNotFoundError:
                if payload.options.fallback_to_mock:
                    return self.mock()
                return build_response(
                    status="failed",
                    version=self.settings.version,
                    errors=[f"Document '{payload.document_id}' was not found."],
                    data={"mode": "real", "document_id": payload.document_id},
                )

            return build_response(
                status="real",
                version=self.settings.version,
                data=DocumentRunData(
                    operation="lookup",
                    document=document,
                    mode="real",
                ).model_dump(mode="json"),
            )

        if payload.filename and payload.content_base64:
            content = base64.b64decode(payload.content_base64)
            created = self.create_document(
                filename=payload.filename,
                content=content,
                request_id=payload.request_id,
                metadata=payload.metadata,
                options=payload.options,
            )
            return build_response(
                status="real",
                version=self.settings.version,
                data=DocumentRunData(
                    operation="create",
                    document=created,
                    mode="real",
                ).model_dump(mode="json"),
            )

        return self.mock()

    def upload(
        self,
        *,
        filename: str,
        content: bytes,
        request_id: str | None = None,
        content_type: str | None = None,
        metadata: dict[str, Any] | None = None,
        options: DocumentOptions | None = None,
    ) -> ModuleResponse:
        document = self.create_document(
            filename=filename,
            content=content,
            request_id=request_id,
            content_type=content_type,
            metadata=metadata,
            options=options,
        )
        return build_response(
            status="real",
            version=self.settings.version,
            data=document.model_dump(mode="json"),
        )

    def list_payload(self) -> ModuleResponse:
        items = [self._to_list_item(document).model_dump(mode="json") for document in self.list_documents()]
        return build_response(
            status="ok",
            version=self.settings.version,
            data={"count": len(items), "items": items},
        )

    def detail_payload(self, document_id: str) -> ModuleResponse:
        document = self.repository.get(document_id)
        return build_response(
            status="ok",
            version=self.settings.version,
            data=document.model_dump(mode="json"),
        )

    def _to_list_item(self, document: DocumentRecord) -> DocumentListItem:
        return DocumentListItem(
            document_id=document.document_id,
            filename=document.filename,
            status=document.status,
            size_bytes=document.size_bytes,
            created_at=document.created_at,
            updated_at=document.updated_at,
        )

    def _normalize_filename(self, filename: str) -> str:
        return Path(filename).name.strip()
