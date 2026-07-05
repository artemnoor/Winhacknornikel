from __future__ import annotations

from typing import Any
from uuid import uuid4

from .adapters import (
    NormalizedBlock,
    ResolvedSlicerSource,
    normalize_blocks,
    resolve_cached_sources,
    slice_blocks,
)
from .config import SlicerSettings
from .repository import SlicedDocumentNotFoundError, SlicerRepository
from .response import ModuleResponse, build_response
from .schemas import (
    SlicedDocumentRecord,
    SlicerBlockInput,
    SlicerCollectionData,
    SlicerMockData,
    SlicerOptions,
    SlicerRunRequest,
    SlicerSlice,
    SlicerStatusData,
)


class SlicerService:
    def __init__(
        self,
        repository: SlicerRepository,
        settings: SlicerSettings | None = None,
    ) -> None:
        self.repository = repository
        self.settings = settings or SlicerSettings()

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "module": self.settings.module_name,
                "healthy": True,
                "mode": "real" if self.settings.use_real_slicer else "mock",
                "strategy": "rule_based",
            },
        )

    def status(self) -> ModuleResponse:
        records = self.repository.list()
        last_document = records[0] if records else None
        return build_response(
            status="ok",
            version=self.settings.version,
            data=SlicerStatusData(
                mode="real" if self.settings.use_real_slicer else "mock",
                cache_dir=str(self.repository.cache_dir),
                documents_count=len(records),
                dependencies=[
                    "fastapi",
                    "pydantic",
                    "pytest",
                    "regex(stdlib re)",
                ],
                last_document=last_document,
            ).model_dump(mode="json"),
            debug={"repository": self.repository.__class__.__name__},
        )

    def mock(self) -> ModuleResponse:
        return build_response(
            status="mock",
            version=self.settings.version,
            data=SlicerMockData(
                example={
                    "document_id": "mock-document-id",
                    "slice_count": 2,
                    "backend": "mock",
                }
            ).model_dump(mode="json"),
            debug={"mode": "demo"},
        )

    def run(self, payload: SlicerRunRequest) -> ModuleResponse:
        return self.slice_document(payload)

    def slice_document(self, payload: SlicerRunRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = SlicerRunRequest(**kwargs)

        if not self.settings.use_real_slicer and payload.options.fallback_to_mock:
            return self.mock()

        resolved_sources = self._resolve_sources(payload)
        blocks = self._collect_blocks(payload, resolved_sources)
        if not blocks:
            if payload.options.fallback_to_mock:
                return self.mock()
            return build_response(
                status="failed",
                version=self.settings.version,
                errors=["No input blocks could be resolved for slicing."],
            )

        document_id = self._default_document_id(payload, resolved_sources)
        slices, debug = slice_blocks(document_id, blocks, payload.options)
        record = self._build_record(payload, resolved_sources, slices, debug, document_id=document_id, blocks=blocks)
        self.repository.save(record)
        return build_response(
            status="real",
            version=self.settings.version,
            data=record.model_dump(mode="json"),
            confidence=debug.get("average_confidence"),
            debug={
                "resolved_sources": [source.__dict__ for source in resolved_sources],
                "rule_based": True,
                "mock_ai_used": debug.get("mock_ai_used", False),
                "boundary_reasons": debug.get("boundary_reasons", []),
            },
        )

    def get_slices(self, document_id: str) -> ModuleResponse:
        record = self.repository.get(document_id)
        return build_response(
            status="ok",
            version=self.settings.version,
            data=SlicerCollectionData(
                document_id=document_id,
                count=len(record.slices),
                items=[slice_item.model_dump(mode="json") for slice_item in record.slices],
            ).model_dump(mode="json"),
        )

    def get_slice(self, slice_id: str) -> ModuleResponse:
        slice_item = self.repository.get_slice(slice_id)
        return build_response(
            status="ok",
            version=self.settings.version,
            data=slice_item.model_dump(mode="json"),
        )

    def _resolve_sources(self, payload: SlicerRunRequest) -> list[ResolvedSlicerSource]:
        resolved_sources: list[ResolvedSlicerSource] = []
        if payload.source_path:
            from pathlib import Path

            path = Path(payload.source_path).expanduser()
            if path.exists():
                resolved_sources.append(
                    ResolvedSlicerSource(
                        document_id=payload.document_id or payload.artifact_id or path.stem,
                        artifact_id=payload.artifact_id,
                        source_path=str(path),
                        filename=path.name,
                        source_kind="path",
                        metadata={},
                        blocks=[],
                        page_count=0,
                    )
                )

        parser_source = resolve_cached_sources(
            document_id=payload.document_id,
            artifact_id=payload.artifact_id,
            parser_roots=self.settings.parser_roots,
            ocr_roots=[],
        )
        if parser_source is not None:
            resolved_sources.append(parser_source)

        ocr_source = resolve_cached_sources(
            document_id=payload.document_id,
            artifact_id=payload.artifact_id,
            parser_roots=[],
            ocr_roots=self.settings.ocr_roots,
        )
        if ocr_source is not None:
            resolved_sources.append(ocr_source)

        return resolved_sources

    def _collect_blocks(self, payload: SlicerRunRequest, resolved_sources: list[ResolvedSlicerSource]) -> list[NormalizedBlock]:
        blocks: list[NormalizedBlock] = []
        if payload.blocks:
            blocks.extend(
                normalize_blocks(
                    payload.blocks,
                    default_source_kind="parser",
                    default_source_backend="parser",
                    start_index=len(blocks),
                )
            )
        if payload.ocr_blocks:
            blocks.extend(
                normalize_blocks(
                    payload.ocr_blocks,
                    default_source_kind="ocr",
                    default_source_backend="ocr",
                    start_index=len(blocks),
                )
            )
        if blocks:
            return blocks
        if not resolved_sources:
            return []
        for source in resolved_sources:
            cached_blocks = source.blocks or []
            if not cached_blocks:
                continue
            blocks.extend(
                normalize_blocks(
                    cached_blocks,
                    default_source_kind=source.source_kind,
                    default_source_backend=source.source_kind,
                    start_index=len(blocks),
                )
            )
        return blocks

    def _build_record(
        self,
        payload: SlicerRunRequest,
        resolved_sources: list[ResolvedSlicerSource],
        slices: list[SlicerSlice],
        debug: dict[str, Any],
        *,
        document_id: str,
        blocks: list[NormalizedBlock],
    ) -> SlicedDocumentRecord:
        primary_source = resolved_sources[0] if resolved_sources else None
        source_path = primary_source.source_path if primary_source else payload.source_path
        filename = primary_source.filename if primary_source else None
        if filename is None and source_path:
            from pathlib import Path

            filename = Path(source_path).name
        return SlicedDocumentRecord(
            document_id=document_id,
            artifact_id=primary_source.artifact_id if primary_source else payload.artifact_id,
            source_path=source_path,
            filename=filename,
            request_id=payload.request_id,
            strategy=payload.options.strategy,
            slicer_backend="rule_based",
            page_count=max((source.page_count for source in resolved_sources), default=self._infer_page_count(blocks)),
            block_count=len(blocks),
            slice_count=len(slices),
            slices=slices,
            source_metadata={
                "resolved_sources": [source.__dict__ for source in resolved_sources],
                "primary_source": primary_source.__dict__ if primary_source else None,
            },
        )

    def _infer_page_count(self, blocks: list[NormalizedBlock]) -> int:
        if not blocks:
            return 0
        return max(block.page_number for block in blocks)

    def _default_document_id(self, payload: SlicerRunRequest, resolved_sources: list[ResolvedSlicerSource]) -> str:
        if payload.document_id:
            return payload.document_id
        if resolved_sources:
            return resolved_sources[0].document_id
        if payload.artifact_id:
            return payload.artifact_id
        if payload.request_id:
            return payload.request_id
        return str(uuid4())
