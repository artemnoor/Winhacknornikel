from __future__ import annotations

import base64
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import StorageSettings
from .repository import StorageArtifactNotFoundError, StorageRepository
from .response import ModuleResponse, build_response
from .schemas import (
    StorageArtifactListItem,
    StorageArtifactRecord,
    StorageArtifactStatus,
    StorageMockData,
    StorageOptions,
    StorageRunData,
    StorageRunRequest,
    StorageStatusData,
)


class StorageService:
    def __init__(
        self,
        repository: StorageRepository,
        settings: StorageSettings | None = None,
    ) -> None:
        self.repository = repository
        self.settings = settings or StorageSettings()

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "module": self.settings.module_name,
                "healthy": True,
                "mode": "real" if self.settings.use_real_storage else "mock",
            },
        )

    def status(self) -> ModuleResponse:
        records = self.repository.list()
        last_artifact = self._to_list_item(records[0]) if records else None
        return build_response(
            status="ok",
            version=self.settings.version,
            data=StorageStatusData(
                mode="real" if self.settings.use_real_storage else "mock",
                storage_dir=str(self.repository.storage_dir),
                artifacts_count=len(records),
                dependencies=["fastapi", "pydantic", "python-multipart", "pytest"],
                last_artifact=last_artifact,
            ).model_dump(mode="json"),
            debug={"repository": self.repository.__class__.__name__},
        )

    def mock(self) -> ModuleResponse:
        return build_response(
            status="mock",
            version=self.settings.version,
            data=StorageMockData(
                example={
                    "artifact_id": "mock-artifact-id",
                    "filename": "mock.txt",
                    "storage_uri": "storage://mock-artifact-id",
                }
            ).model_dump(mode="json"),
            debug={"mode": "demo"},
        )

    def upload(
        self,
        filename: str,
        content: bytes,
        *,
        request_id: str | None = None,
        document_id: str | None = None,
        content_type: str | None = None,
        metadata: dict[str, Any] | None = None,
        options: StorageOptions | None = None,
    ) -> ModuleResponse:
        options = options or StorageOptions()
        normalized_filename = self._normalize_filename(filename) if options.normalize_filename else filename
        checksum = self.repository.checksum(content)
        now = datetime.now(timezone.utc)
        record = StorageArtifactRecord(
            filename=normalized_filename,
            document_id=document_id,
            content_type=content_type,
            size_bytes=len(content),
            checksum_sha256=checksum,
            storage_uri="",
            status=StorageArtifactStatus.stored,
            request_id=request_id,
            metadata=metadata or {},
            created_at=now,
            updated_at=now,
        )
        record = record.model_copy(update={"storage_uri": self._build_storage_uri(record.artifact_id)})
        if options.persist_metadata or options.persist_content:
            self.repository.save(
                record,
                content,
                persist_content=options.persist_content,
                persist_metadata=options.persist_metadata,
            )
        return build_response(
            status="real",
            version=self.settings.version,
            data=record.model_dump(mode="json"),
        )

    def get_artifact(self, artifact_id: str) -> StorageArtifactRecord:
        return self.repository.get(artifact_id)

    def list_artifacts(self, document_id: str | None = None) -> list[StorageArtifactRecord]:
        return self.repository.list(document_id=document_id)

    def detail_payload(self, artifact_id: str) -> ModuleResponse:
        artifact = self.repository.get(artifact_id)
        return build_response(
            status="ok",
            version=self.settings.version,
            data=artifact.model_dump(mode="json"),
        )

    def list_payload(self, document_id: str | None = None) -> ModuleResponse:
        items = [self._to_list_item(artifact).model_dump(mode="json") for artifact in self.list_artifacts(document_id)]
        return build_response(
            status="ok",
            version=self.settings.version,
            data={"count": len(items), "items": items},
        )

    def run(self, payload: StorageRunRequest) -> ModuleResponse:
        if payload.artifact_id:
            try:
                artifact = self.repository.get(payload.artifact_id)
            except StorageArtifactNotFoundError:
                if payload.options.fallback_to_mock:
                    return self.mock()
                return build_response(
                    status="failed",
                    version=self.settings.version,
                    errors=[f"Artifact '{payload.artifact_id}' was not found."],
                    data={"mode": "real", "artifact_id": payload.artifact_id},
                )

            return build_response(
                status="real",
                version=self.settings.version,
                data=StorageRunData(
                    operation="lookup",
                    mode="real",
                    artifact=artifact,
                ).model_dump(mode="json"),
            )

        if payload.filename and payload.content_base64:
            content = base64.b64decode(payload.content_base64)
            created = self.upload(
                filename=payload.filename,
                content=content,
                request_id=payload.request_id,
                document_id=payload.document_id,
                metadata=payload.metadata,
                options=payload.options,
            )
            return build_response(
                status="real",
                version=self.settings.version,
                data=StorageRunData(
                    operation="create",
                    mode="real",
                    artifact=StorageArtifactRecord.model_validate(created.data),
                ).model_dump(mode="json"),
            )

        if payload.document_id:
            artifacts = self.list_artifacts(document_id=payload.document_id)
            return build_response(
                status="real",
                version=self.settings.version,
                data=StorageRunData(
                    operation="list_by_document",
                    mode="real",
                    artifacts=[self._to_list_item(artifact) for artifact in artifacts],
                ).model_dump(mode="json"),
            )

        return self.mock()

    def download_path(self, artifact_id: str) -> Path:
        return self.repository.storage_dir / artifact_id / "content.bin"

    def _to_list_item(self, artifact: StorageArtifactRecord) -> StorageArtifactListItem:
        return StorageArtifactListItem(
            artifact_id=artifact.artifact_id,
            filename=artifact.filename,
            document_id=artifact.document_id,
            status=artifact.status,
            size_bytes=artifact.size_bytes,
            storage_uri=artifact.storage_uri,
            created_at=artifact.created_at,
            updated_at=artifact.updated_at,
        )

    def _normalize_filename(self, filename: str) -> str:
        return Path(filename).name.strip()

    def _build_storage_uri(self, artifact_id: str) -> str:
        return f"storage://{artifact_id}"
