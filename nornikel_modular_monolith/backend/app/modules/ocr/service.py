from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from PIL import Image

from .adapters import load_page_images_from_source, load_parser_page_text_lengths, ocr_image
from .config import OcrSettings
from .repository import OcrRepository
from .response import ModuleResponse, build_response
from .schemas import (
    OcrBlock,
    OcrCollectionData,
    OcrDocumentRecord,
    OcrMockData,
    OcrOptions,
    OcrPageInput,
    OcrPageResult,
    OcrRunRequest,
    OcrSourceInfo,
    OcrSourceKind,
    OcrStatusData,
)


class OcrSourceNotFoundError(FileNotFoundError):
    pass


class OcrService:
    def __init__(
        self,
        repository: OcrRepository,
        settings: OcrSettings | None = None,
    ) -> None:
        self.repository = repository
        self.settings = settings or OcrSettings()

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "module": self.settings.module_name,
                "healthy": True,
                "mode": "mock" if self._configured_backend() == "mock" else "real",
                "backend": self._configured_backend(),
            },
        )

    def status(self) -> ModuleResponse:
        records = self.repository.list()
        last_document = records[0] if records else None
        return build_response(
            status="ok",
            version=self.settings.version,
            data=OcrStatusData(
                mode="mock" if self._configured_backend() == "mock" else "real",
                backend=self._configured_backend(),
                language=self.settings.language,
                ocr_version=self.settings.ocr_version,
                cache_dir=str(self.repository.cache_dir),
                documents_count=len(records),
                source_roots=[str(path) for path in self.settings.source_roots],
                dependencies=[
                    "fastapi",
                    "pydantic",
                    "pytest",
                    "Pillow",
                    "opencv-python-headless",
                    "pytesseract",
                    "PyMuPDF",
                    "paddleocr(optional)",
                ],
                last_document=last_document,
            ).model_dump(mode="json"),
            debug={"repository": self.repository.__class__.__name__},
        )

    def mock(self) -> ModuleResponse:
        return build_response(
            status="mock",
            version=self.settings.version,
            data=OcrMockData(
                example={
                    "document_id": "mock-document-id",
                    "page_count": 1,
                    "backend": "mock",
                }
            ).model_dump(mode="json"),
            debug={"mode": "demo"},
        )

    def run(self, payload: OcrRunRequest) -> ModuleResponse:
        if payload.pages:
            return self.run_page(payload)
        return self.run_document(payload)

    def run_page(self, payload: OcrRunRequest) -> ModuleResponse:
        if self._configured_backend(payload) == "mock":
            return self.mock()
        if not payload.pages and not payload.source_path and not payload.document_id and not payload.artifact_id:
            return self.mock()
        return self._run_payload(payload, single_page=True)

    def run_document(self, payload: OcrRunRequest) -> ModuleResponse:
        if self._configured_backend(payload) == "mock":
            return self.mock()
        if not payload.pages and not payload.source_path and not payload.document_id and not payload.artifact_id:
            return self.mock()
        return self._run_payload(payload, single_page=False)

    def get_ocr_blocks(self, document_id: str) -> ModuleResponse:
        record = self.repository.get(document_id)
        return build_response(
            status="ok",
            version=self.settings.version,
            data=OcrCollectionData(
                document_id=document_id,
                count=len(record.blocks),
                items=[block.model_dump(mode="json") for block in record.blocks],
            ).model_dump(mode="json"),
        )

    def _run_payload(self, payload: OcrRunRequest, *, single_page: bool) -> ModuleResponse:
        backend = self._configured_backend(payload)
        if backend == "mock":
            return self.mock()

        # === Optimization: skip-text-pages — EARLY CHECK ===
        # Check parser cache BEFORE loading/rendering page images. If the parser already
        # extracted enough text on every page, we don't need to load the source at all.
        # This is the whole point of the optimization: avoid rendering PDF pages to images
        # (expensive — fitz.get_pixmap for every page) when the text layer is already there.
        skip_text_pages = payload.options.skip_text_pages
        skip_threshold = max(0, int(payload.options.skip_text_min_chars or 0))
        skipped_pages: list[int] = []
        parser_text_lengths: dict[int, int] | None = None
        early_skip_lookup_id = (
            payload.document_id
            or payload.artifact_id
        )
        if skip_text_pages and early_skip_lookup_id:
            parser_text_lengths = load_parser_page_text_lengths(
                early_skip_lookup_id,
                list(self.settings.source_roots),
            )

        # If we have parser text lengths, check whether ALL known pages already have text.
        # Only do the early skip when parser knows about pages — otherwise we'd skip OCR
        # for documents that haven't been parsed yet (and OCR might be the only text source).
        if parser_text_lengths and len(parser_text_lengths) > 0:
            all_pages_have_text = all(
                text_length >= skip_threshold
                for text_length in parser_text_lengths.values()
            )
            if all_pages_have_text:
                skipped_pages = sorted(parser_text_lengths.keys())
                return build_response(
                    status="skipped",
                    version=self.settings.version,
                    data={
                        "document_id": payload.document_id or payload.artifact_id,
                        "skipped_pages": skipped_pages,
                        "skipped_count": len(skipped_pages),
                        "reason": "all pages already have text extracted by parser",
                        "skip_text_min_chars": skip_threshold,
                    },
                    debug={
                        "parser_text_lengths": parser_text_lengths,
                        "ocr_backend": backend,
                        "early_skip": True,
                    },
                )

        # Either skip_text_pages is off, or parser doesn't have info — proceed to load images.
        source_info = self._resolve_source(payload)
        page_sources = self._collect_pages(payload, source_info, single_page=single_page)
        if not page_sources:
            if payload.options.fallback_to_mock:
                return self.mock()
            return build_response(
                status="failed",
                version=self.settings.version,
                errors=["No OCR source could be resolved."],
            )

        # If parser text lengths are available (but not all pages had text), filter out
        # the text-rich pages — only run OCR on the genuinely empty/scanned pages.
        if parser_text_lengths:
            kept: list[tuple[Any, int, dict[str, Any]]] = []
            for image, page_number, metadata in page_sources:
                text_length = parser_text_lengths.get(page_number, 0)
                if text_length >= skip_threshold:
                    skipped_pages.append(page_number)
                    continue
                kept.append((image, page_number, metadata))
            page_sources = kept

        if not page_sources and skipped_pages:
            return build_response(
                status="skipped",
                version=self.settings.version,
                data={
                    "document_id": payload.document_id or (source_info.document_id if source_info else None),
                    "skipped_pages": skipped_pages,
                    "skipped_count": len(skipped_pages),
                    "reason": "all pages already have text extracted by parser",
                    "skip_text_min_chars": skip_threshold,
                },
                debug={
                    "parser_text_lengths": parser_text_lengths,
                    "ocr_backend": backend,
                },
            )
        if not page_sources:
            if payload.options.fallback_to_mock:
                return self.mock()
            return build_response(
                status="failed",
                version=self.settings.version,
                errors=["No OCR source could be resolved after filtering."],
            )

        pages: list[OcrPageResult] = []
        blocks: list[OcrBlock] = []
        backend_name = "mock"
        confidences: list[float] = []

        for image, page_number, metadata in page_sources[: payload.options.max_pages or None]:
            try:
                page_blocks, page_text, page_confidence, backend_name = ocr_image(
                    image,
                    page_number=page_number,
                    options=payload.options,
                    backend=backend,
                    language=self.settings.language,
                    ocr_version=self.settings.ocr_version,
                )
            except Exception as exc:
                if payload.options.fallback_to_mock:
                    return self.mock()
                return build_response(
                    status="failed",
                    version=self.settings.version,
                    errors=[f"OCR failed for page {page_number}: {exc}"],
                )
            pages.append(
                OcrPageResult(
                    page_number=page_number,
                    text=page_text or metadata.get("text_hint", ""),
                    blocks=page_blocks,
                    confidence=page_confidence,
                    width=image.width,
                    height=image.height,
                    source_path=metadata.get("source_path"),
                    source_kind=metadata.get("source_kind", OcrSourceKind.page_input),
                )
            )
            blocks.extend(page_blocks)
            if page_confidence is not None:
                confidences.append(page_confidence)

        document_id = source_info.document_id if source_info else self._default_document_id(payload)
        record = OcrDocumentRecord(
            document_id=document_id,
            artifact_id=source_info.artifact_id if source_info else payload.artifact_id,
            source_kind=source_info.source_kind if source_info else OcrSourceKind.page_input,
            source_path=source_info.source_path if source_info else payload.source_path or "",
            filename=source_info.filename if source_info else self._default_filename(payload),
            content_type=source_info.content_type if source_info else None,
            ocr_backend=backend_name,
            page_count=len(pages),
            block_count=len(blocks),
            pages=pages,
            blocks=blocks,
            request_id=payload.request_id,
            source_metadata=source_info.metadata if source_info else {},
        )
        self.repository.save(record)
        response = build_response(
            status="real",
            version=self.settings.version,
            data=record.model_dump(mode="json"),
            confidence=(sum(confidences) / len(confidences)) if confidences else None,
            debug={
                "resolved_source": source_info.model_dump(mode="json") if source_info else None,
                "ocr_backend": backend_name,
                "skipped_pages": skipped_pages,
                "skipped_count": len(skipped_pages),
                "parser_text_lengths": parser_text_lengths,
            },
        )
        return response

    def _collect_pages(
        self,
        payload: OcrRunRequest,
        source_info: OcrSourceInfo | None,
        *,
        single_page: bool,
    ) -> list[tuple[Any, int, dict[str, Any]]]:
        if payload.pages:
            page_images: list[tuple[Any, int, dict[str, Any]]] = []
            for index, page in enumerate(payload.pages, start=1):
                if page.image_path:
                    path = Path(page.image_path)
                    if path.exists():
                        for image in load_page_images_from_source(
                            OcrSourceInfo(
                                document_id=payload.document_id or payload.artifact_id or self._default_document_id(payload),
                                artifact_id=payload.artifact_id,
                                source_kind=OcrSourceKind.page_input,
                                source_path=str(path),
                                filename=path.name,
                            ),
                            [],
                        ):
                            page_images.append((image[0], page.page_number or index, {"text_hint": page.text_hint, "source_kind": OcrSourceKind.page_input, "source_path": str(path)}))
                            break
                        continue
                if page.image_base64:
                    image = Image.open(io.BytesIO(base64.b64decode(page.image_base64))).convert("RGB")
                    page_images.append((image, page.page_number or index, {"text_hint": page.text_hint, "source_kind": OcrSourceKind.page_input, "source_path": None}))
            return page_images[:1] if single_page else page_images

        if source_info is None:
            return []
        page_images = load_page_images_from_source(source_info, [])
        decorated = []
        for image, page_number, metadata in page_images:
            decorated.append((image, page_number, {"source_path": source_info.source_path, "source_kind": source_info.source_kind, **metadata}))
        return decorated[:1] if single_page else decorated

    def _resolve_source(self, payload: OcrRunRequest) -> OcrSourceInfo | None:
        if payload.source_path:
            path = Path(payload.source_path).expanduser()
            if path.exists():
                return self._build_source_info(
                    source_path=path,
                    document_id=payload.document_id or payload.artifact_id or path.stem,
                    artifact_id=payload.artifact_id,
                    source_kind=OcrSourceKind.path,
                )

        identifiers = [
            (payload.document_id, OcrSourceKind.document_id),
            (payload.artifact_id, OcrSourceKind.artifact_id),
        ]
        for identifier, kind in identifiers:
            if not identifier:
                continue
            for root in self.settings.source_roots:
                candidate_root = Path(root) / identifier
                content_path = candidate_root / "content.bin"
                if content_path.exists():
                    metadata = self._load_metadata(candidate_root)
                    filename = metadata.get("filename") or content_path.name
                    content_type = metadata.get("content_type")
                    return self._build_source_info(
                        source_path=content_path,
                        document_id=identifier,
                        artifact_id=identifier if kind is OcrSourceKind.artifact_id else payload.artifact_id,
                        source_kind=kind,
                        filename=filename,
                        content_type=content_type,
                        metadata=metadata,
                    )
                parsed_path = candidate_root / "parsed.json"
                if parsed_path.exists():
                    metadata = self._load_metadata(candidate_root)
                    source_path = metadata.get("source_path")
                    if source_path and Path(source_path).exists():
                        filename = metadata.get("filename") or Path(source_path).name
                        content_type = metadata.get("content_type")
                        return self._build_source_info(
                            source_path=Path(source_path),
                            document_id=identifier,
                            artifact_id=payload.artifact_id,
                            source_kind=kind,
                            filename=filename,
                            content_type=content_type,
                            metadata=metadata,
                        )
        return None

    def _load_metadata(self, candidate_root: Path) -> dict[str, Any]:
        for name in ("metadata.json", "parsed.json", "ocr.json"):
            path = candidate_root / name
            if not path.exists():
                continue
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _build_source_info(
        self,
        *,
        source_path: Path,
        document_id: str,
        artifact_id: str | None,
        source_kind: OcrSourceKind,
        filename: str | None = None,
        content_type: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> OcrSourceInfo:
        if filename is None:
            filename = source_path.name
        if content_type is None:
            content_type = self._guess_content_type(source_path, filename)
        return OcrSourceInfo(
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
        if suffix in {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}:
            return f"image/{suffix.lstrip('.')}"
        return None

    def _default_document_id(self, payload: OcrRunRequest) -> str:
        return payload.document_id or payload.artifact_id or payload.request_id or str(uuid4())

    def _default_filename(self, payload: OcrRunRequest) -> str:
        if payload.source_path:
            return Path(payload.source_path).name
        return f"{self._default_document_id(payload)}.png"

    def _configured_backend(self, payload: OcrRunRequest | None = None) -> str:
        requested = payload.options.preferred_backend if payload else "auto"
        requested = (requested or "auto").strip().lower()
        if requested == "auto":
            requested = self.settings.backend
        if not self.settings.use_real_ocr:
            return "mock"
        if requested not in {"paddle", "tesseract", "auto", "mock"}:
            return "auto"
        return requested
