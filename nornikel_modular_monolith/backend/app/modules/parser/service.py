from __future__ import annotations

from pathlib import Path
from time import perf_counter
from typing import Any

from .adapters import ParsedArtifact, parse_local_file
from .config import ParserSettings
from .repository import ParsedDocumentNotFoundError, ParserRepository
from .response import ModuleResponse, build_response
from .schemas import (
    ParsedDocumentRecord,
    ParserArtifactKind,
    ParserCollectionData,
    ParserMockData,
    ParserRunRequest,
    ParserSourceInfo,
    ParserStatusData,
)


class ParserSourceNotFoundError(FileNotFoundError):
    pass


class ParserService:
    def __init__(
        self,
        repository: ParserRepository,
        settings: ParserSettings | None = None,
    ) -> None:
        self.repository = repository
        self.settings = settings or ParserSettings()

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "module": self.settings.module_name,
                "healthy": True,
                "mode": "real" if self.settings.use_real_parser else "mock",
            },
        )

    def status(self) -> ModuleResponse:
        records = self.repository.list()
        last_document = records[0] if records else None
        return build_response(
            status="ok",
            version=self.settings.version,
            data=ParserStatusData(
                mode="real" if self.settings.use_real_parser else "mock",
                cache_dir=str(self.repository.cache_dir),
                parsed_documents_count=len(records),
                source_roots=[str(path) for path in self.settings.source_roots],
                dependencies=["fastapi", "pydantic", "pytest", "PyMuPDF", "pdfplumber", "python-docx", "openpyxl", "pandas"],
                last_document=last_document,
            ).model_dump(mode="json"),
            debug={"repository": self.repository.__class__.__name__},
        )

    def mock(self) -> ModuleResponse:
        return build_response(
            status="mock",
            version=self.settings.version,
            data=ParserMockData(
                example={
                    "document_id": "mock-document-id",
                    "page_count": 1,
                    "backend": "fallback",
                }
            ).model_dump(mode="json"),
            debug={"mode": "demo"},
        )

    def parse_document(self, payload: ParserRunRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = ParserRunRequest(**kwargs)

        source_info = self._resolve_source(payload)
        if source_info is None:
            if payload.options.fallback_to_mock:
                return self.mock()
            return build_response(
                status="failed",
                version=self.settings.version,
                errors=["No source path, document_id, or artifact_id could be resolved."],
            )

        artifact = parse_local_file(
            Path(source_info.source_path),
            extract_blocks=payload.options.extract_blocks,
            extract_tables=payload.options.extract_tables,
            extract_images=payload.options.extract_images,
            prefer_optional_backends=payload.options.prefer_optional_backends,
            max_pages=payload.options.max_pages,
            table_timeout_seconds=self.settings.table_timeout_seconds,
            filename_hint=source_info.filename,
        )
        record = self._build_record(payload, source_info, artifact)

        save_start = perf_counter()
        persisted_record = self.repository.save(
            record,
            pages=artifact.pages,
            blocks=artifact.blocks,
            tables=artifact.tables,
            images=artifact.images,
        )
        save_elapsed = perf_counter() - save_start
        persisted_record.timings["save_json"] = save_elapsed
        self.repository.save_summary(persisted_record)
        response_payload = persisted_record.model_dump(mode="json")

        response_start = perf_counter()
        response = build_response(
            status="real",
            version=self.settings.version,
            data=response_payload,
            confidence=0.86 if persisted_record.page_count else 0.5,
            debug={
                "resolved_source": source_info.model_dump(mode="json"),
                "parser_backend": persisted_record.parser_backend,
                "warnings": artifact.warnings,
                "timings": persisted_record.timings,
            },
        )
        response_elapsed = perf_counter() - response_start
        response.data.setdefault("timings", {})["response_build"] = response_elapsed
        response.debug.setdefault("timings", {})["response_build"] = response_elapsed
        response.debug["save_json"] = save_elapsed
        response.debug["warnings"] = artifact.warnings
        persisted_record.timings["response_build"] = response_elapsed
        self.repository.save_summary(persisted_record)
        return response

    def run(self, payload: ParserRunRequest) -> ModuleResponse:
        return self.parse_document(payload)

    def get_parsed_document(self, document_id: str) -> ParsedDocumentRecord:
        return self.repository.get(document_id)

    def get_pages(self, document_id: str, *, limit: int = 100, offset: int = 0) -> ModuleResponse:
        items, total = self.repository.load_collection(document_id, "pages", limit=limit, offset=offset)
        return build_response(
            status="ok",
            version=self.settings.version,
            data=ParserCollectionData(
                document_id=document_id,
                count=total,
                limit=limit,
                offset=offset,
                returned_count=len(items),
                items=items,
            ).model_dump(mode="json"),
        )

    def get_blocks(self, document_id: str, *, limit: int = 100, offset: int = 0) -> ModuleResponse:
        items, total = self.repository.load_collection(document_id, "blocks", limit=limit, offset=offset)
        return build_response(
            status="ok",
            version=self.settings.version,
            data=ParserCollectionData(
                document_id=document_id,
                count=total,
                limit=limit,
                offset=offset,
                returned_count=len(items),
                items=items,
            ).model_dump(mode="json"),
        )

    def get_tables(self, document_id: str, *, limit: int = 100, offset: int = 0) -> ModuleResponse:
        items, total = self.repository.load_collection(document_id, "tables", limit=limit, offset=offset)
        return build_response(
            status="ok",
            version=self.settings.version,
            data=ParserCollectionData(
                document_id=document_id,
                count=total,
                limit=limit,
                offset=offset,
                returned_count=len(items),
                items=items,
            ).model_dump(mode="json"),
        )

    def get_images(self, document_id: str, *, limit: int = 100, offset: int = 0) -> ModuleResponse:
        items, total = self.repository.load_collection(document_id, "images", limit=limit, offset=offset)
        return build_response(
            status="ok",
            version=self.settings.version,
            data=ParserCollectionData(
                document_id=document_id,
                count=total,
                limit=limit,
                offset=offset,
                returned_count=len(items),
                items=items,
            ).model_dump(mode="json"),
        )

    def _resolve_source(self, payload: ParserRunRequest) -> ParserSourceInfo | None:
        if payload.source_path:
            path = Path(payload.source_path).expanduser()
            if path.exists():
                return self._build_source_info(
                    source_path=path,
                    document_id=payload.document_id or payload.artifact_id or path.stem,
                    artifact_id=payload.artifact_id,
                    source_kind=ParserArtifactKind.path,
                )

        identifiers = [
            (payload.document_id, ParserArtifactKind.document_id),
            (payload.artifact_id, ParserArtifactKind.artifact_id),
        ]
        for identifier, kind in identifiers:
            if not identifier:
                continue
            source_info = self._resolve_from_roots(identifier, kind)
            if source_info is not None:
                return source_info
        return None

    def _resolve_from_roots(self, identifier: str, kind: ParserArtifactKind) -> ParserSourceInfo | None:
        for root in self.settings.source_roots:
            candidate_root = Path(root) / identifier
            content_path = candidate_root / "content.bin"
            if not content_path.exists():
                continue
            metadata_path = candidate_root / "metadata.json"
            metadata: dict[str, Any] = {}
            filename = content_path.name
            content_type: str | None = None
            if metadata_path.exists():
                try:
                    import json

                    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                except Exception:
                    metadata = {}
                filename = metadata.get("filename") or filename
                content_type = metadata.get("content_type")
            return self._build_source_info(
                source_path=content_path,
                document_id=identifier,
                artifact_id=identifier if kind is ParserArtifactKind.artifact_id else None,
                source_kind=kind,
                filename=filename,
                content_type=content_type,
                metadata=metadata,
            )
        return None

    def _build_source_info(
        self,
        *,
        source_path: Path,
        document_id: str,
        artifact_id: str | None,
        source_kind: ParserArtifactKind,
        filename: str | None = None,
        content_type: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ParserSourceInfo:
        if filename is None:
            filename = source_path.name
        if content_type is None:
            content_type = self._guess_content_type(source_path, filename)
        return ParserSourceInfo(
            document_id=document_id,
            artifact_id=artifact_id,
            source_kind=source_kind,
            source_path=str(source_path),
            filename=filename,
            content_type=content_type,
            metadata=metadata or {},
        )

    def _guess_content_type(self, path: Path, filename: str) -> str | None:
        suffix = Path(filename).suffix.lower() or path.suffix.lower()
        if suffix == ".pdf":
            return "application/pdf"
        if suffix == ".docx":
            return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        if suffix == ".doc":
            return "application/msword"
        if suffix in {".xlsx", ".xlsm", ".xls"}:
            return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if suffix in {".txt", ".md", ".csv", ".log"}:
            return "text/plain"
        return None

    def _build_record(
        self,
        payload: ParserRunRequest,
        source_info: ParserSourceInfo,
        artifact: ParsedArtifact,
    ) -> ParsedDocumentRecord:
        document_id = source_info.document_id
        return ParsedDocumentRecord(
            document_id=document_id,
            artifact_id=source_info.artifact_id,
            source_kind=source_info.source_kind,
            source_path=source_info.source_path,
            filename=source_info.filename,
            content_type=source_info.content_type,
            parser_backend=artifact.backend,
            page_count=len(artifact.pages),
            block_count=len(artifact.blocks),
            table_count=len(artifact.tables),
            image_count=len(artifact.images),
            timings=dict(artifact.timings),
            warnings=list(artifact.warnings),
            request_id=payload.request_id,
            source_metadata=source_info.metadata,
        )

    def _ensure_document(self, document_id: str) -> ParsedDocumentRecord:
        try:
            return self.repository.get(document_id)
        except ParsedDocumentNotFoundError as exc:
            raise exc
