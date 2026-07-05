from __future__ import annotations

import base64
import os
import json
import importlib.util
from functools import lru_cache
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps, ImageSequence

from .schemas import OcrBlock, OcrOptions, OcrPageInput, OcrPageResult, OcrSourceInfo, OcrSourceKind


def _module_available(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def _normalize_backend(value: str) -> str:
    normalized = (value or "auto").strip().lower()
    if normalized not in {"paddle", "tesseract", "auto", "mock"}:
        return "auto"
    return normalized


def _load_pil_from_base64(image_base64: str) -> Image.Image:
    import io

    return Image.open(io.BytesIO(base64.b64decode(image_base64))).convert("RGB")


def _load_pil_from_path(path: Path, filename_hint: str | None = None) -> list[Image.Image]:
    suffix = path.suffix.lower()
    # Storage modules save content as "content.bin" (no extension). If the path's
    # suffix is empty or ".bin", fall back to the filename hint to detect file type.
    # Without this, a PDF stored as content.bin would fail Image.open() and return [].
    if suffix in {"", ".bin"} and filename_hint:
        suffix = Path(filename_hint).suffix.lower()
    if suffix == ".pdf":
        return _load_pdf_pages(path)
    try:
        image = Image.open(path)
    except Exception:
        return []
    frames = [frame.convert("RGB") for frame in ImageSequence.Iterator(image)]
    return frames or [image.convert("RGB")]


def _load_pdf_pages(path: Path) -> list[Image.Image]:
    import fitz  # type: ignore

    document = fitz.open(path)
    images: list[Image.Image] = []
    for page in document:
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
        images.append(Image.frombytes("RGB", [pix.width, pix.height], pix.samples))
    return images


def resolve_source_path(source_info: OcrSourceInfo) -> Path:
    return Path(source_info.source_path)


def load_page_images_from_source(source_info: OcrSourceInfo, pages: list[OcrPageInput]) -> list[tuple[Image.Image, int, dict[str, Any]]]:
    if pages:
        loaded: list[tuple[Image.Image, int, dict[str, Any]]] = []
        for index, page in enumerate(pages, start=1):
            page_number = page.page_number or index
            if page.image_path:
                page_images = _load_pil_from_path(Path(page.image_path), filename_hint=page.image_path)
                if not page_images:
                    continue
                loaded.append((page_images[0], page_number, page.metadata))
                continue
            if page.image_base64:
                loaded.append((_load_pil_from_base64(page.image_base64), page_number, page.metadata))
        return loaded

    source_path = resolve_source_path(source_info)
    if source_path.exists():
        # Pass filename hint so PDFs stored as content.bin are detected correctly.
        images = _load_pil_from_path(source_path, filename_hint=source_info.filename)
        return [(image, index, {}) for index, image in enumerate(images, start=1)]
    return []


def load_parser_page_text_lengths(
    document_id: str,
    parser_roots: list[Path],
) -> dict[int, int] | None:
    """Look up per-page text_length from the parser cache.

    Returns ``None`` if no parser cache entry exists for this document_id.
    Otherwise returns a dict ``{page_number: text_length}``.
    Used by the OCR skip-text-pages optimization so OCR doesn't run on
    pages where parser (PyMuPDF) already extracted a usable text layer.
    """
    if not document_id or not parser_roots:
        return None
    for root in parser_roots:
        if not root:
            continue
        # Match the parser repo's layout: {cache_dir}/{document_id}/pages.jsonl
        candidate = Path(root) / document_id / "pages.jsonl"
        if not candidate.exists():
            # Fall back to summary.json (single-file mode) which contains pages inline.
            summary_path = Path(root) / document_id / "summary.json"
            if summary_path.exists():
                try:
                    payload = json.loads(summary_path.read_text(encoding="utf-8"))
                except Exception:
                    continue
                pages = payload.get("pages") or []
                if not pages:
                    continue
                result: dict[int, int] = {}
                for page in pages:
                    page_number = page.get("page_number")
                    text_length = page.get("text_length") or 0
                    if page_number is not None:
                        result[int(page_number)] = int(text_length)
                return result
            continue
        # Stream the JSONL file — do NOT load the whole file into memory as a list.
        result = {}
        try:
            with candidate.open("r", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        page = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    page_number = page.get("page_number")
                    text_length = page.get("text_length") or 0
                    if page_number is not None:
                        result[int(page_number)] = int(text_length)
        except Exception:
            continue
        return result
    return None


def preprocess_image(image: Image.Image) -> Image.Image:
    image = ImageOps.exif_transpose(image).convert("RGB")
    array = np.array(image)
    gray = cv2.cvtColor(array, cv2.COLOR_RGB2GRAY)
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    _, thresh = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return Image.fromarray(thresh)


def _group_tesseract_data(image: Image.Image, page_number: int) -> tuple[list[OcrBlock], str, float | None]:
    from pytesseract import Output, image_to_data, image_to_string  # type: ignore

    data = image_to_data(image, output_type=Output.DICT, config="--oem 3 --psm 6")
    groups: dict[tuple[int, int, int], dict[str, Any]] = {}
    for idx, text in enumerate(data["text"]):
        text = (text or "").strip()
        if not text:
            continue
        try:
            conf = float(data["conf"][idx])
        except Exception:
            conf = -1.0
        if conf < 0:
            continue
        key = (int(data["block_num"][idx]), int(data["par_num"][idx]), int(data["line_num"][idx]))
        group = groups.setdefault(
            key,
            {"words": [], "confs": [], "left": [], "top": [], "right": [], "bottom": []},
        )
        left = int(data["left"][idx])
        top = int(data["top"][idx])
        width = int(data["width"][idx])
        height = int(data["height"][idx])
        group["words"].append(text)
        group["confs"].append(conf)
        group["left"].append(left)
        group["top"].append(top)
        group["right"].append(left + width)
        group["bottom"].append(top + height)

    blocks: list[OcrBlock] = []
    for index, (key, group) in enumerate(sorted(groups.items()), start=1):
        text = " ".join(group["words"]).strip()
        if not text:
            continue
        bbox = [float(min(group["left"])), float(min(group["top"])), float(max(group["right"])), float(max(group["bottom"]))]
        blocks.append(
            OcrBlock(
                block_id=f"line-{page_number}-{index}",
                page_number=page_number,
                text=text,
                bbox=bbox,
                confidence=sum(group["confs"]) / len(group["confs"]),
                source_backend="tesseract",
                word_count=len(group["words"]),
            )
        )

    if not blocks:
        fallback_text = image_to_string(image, config="--oem 3 --psm 6").strip()
        if fallback_text:
            blocks.append(
                OcrBlock(
                    block_id=f"line-{page_number}-1",
                    page_number=page_number,
                    text=fallback_text,
                    bbox=None,
                    confidence=None,
                    source_backend="tesseract",
                    word_count=len(fallback_text.split()),
                )
            )

    page_text = "\n".join(block.text for block in blocks).strip()
    page_confidence = sum(block.confidence for block in blocks if block.confidence is not None) / len(
        [block for block in blocks if block.confidence is not None]
    ) if any(block.confidence is not None for block in blocks) else None
    return blocks, page_text, page_confidence


def _paddle_available() -> bool:
    return _module_available("paddleocr")


@lru_cache(maxsize=4)
def _get_paddle_client(language: str, ocr_version: str):
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    os.environ.setdefault("DISABLE_MODEL_SOURCE_CHECK", "True")
    from paddleocr import PaddleOCR  # type: ignore

    return PaddleOCR(
        lang=language,
        ocr_version=ocr_version,
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        return_word_box=False,
    )


def _normalize_paddle_result(result: Any) -> list[list[Any]]:
    if not result:
        return []
    if isinstance(result, tuple):
        result = list(result)
    if isinstance(result, list) and len(result) == 1 and isinstance(result[0], list):
        inner = result[0]
        if not inner:
            return []
        if all(isinstance(item, list) and len(item) == 2 for item in inner):
            return inner
    if isinstance(result, list) and all(isinstance(item, list) and len(item) == 2 for item in result):
        return result
    return []


def _ocr_with_paddle(
    image: Image.Image,
    page_number: int,
    *,
    language: str,
    ocr_version: str,
) -> tuple[list[OcrBlock], str, float | None]:
    ocr = _get_paddle_client(language, ocr_version)
    result = ocr.ocr(np.array(image), cls=True)
    lines = _normalize_paddle_result(result)
    blocks: list[OcrBlock] = []
    texts: list[str] = []
    confidences: list[float] = []
    for index, line in enumerate(lines, start=1):
        if not line or len(line) != 2:
            continue
        box, score = line
        if not box or not score:
            continue
        text, conf = score
        points = [float(coord) for point in box for coord in point]
        xs = points[0::2]
        ys = points[1::2]
        blocks.append(
            OcrBlock(
                block_id=f"line-{page_number}-{index}",
                page_number=page_number,
                text=text.strip(),
                bbox=[min(xs), min(ys), max(xs), max(ys)],
                confidence=float(conf) * 100.0,
                source_backend="paddleocr",
                word_count=len(text.split()),
            )
        )
        texts.append(text.strip())
        confidences.append(float(conf) * 100.0)
    return blocks, "\n".join(texts).strip(), (sum(confidences) / len(confidences) if confidences else None)


def ocr_image(
    image: Image.Image,
    *,
    page_number: int,
    options: OcrOptions,
    backend: str,
    language: str,
    ocr_version: str,
) -> tuple[list[OcrBlock], str, float | None, str]:
    image = preprocess_image(image) if options.preprocess else image.convert("RGB")
    requested = _normalize_backend(backend)

    if requested == "mock":
        raise RuntimeError("mock backend requested")

    paddle_error: Exception | None = None
    if requested in {"paddle", "auto"} and _paddle_available():
        try:
            blocks, text, confidence = _ocr_with_paddle(
                image,
                page_number,
                language=language,
                ocr_version=ocr_version,
            )
            return blocks, text, confidence, "paddleocr"
        except Exception as exc:
            paddle_error = exc

    if requested in {"tesseract", "paddle", "auto"}:
        try:
            blocks, text, confidence = _group_tesseract_data(image, page_number)
            return blocks, text, confidence, "tesseract"
        except Exception as exc:
            if paddle_error is not None:
                raise RuntimeError("PaddleOCR and Tesseract backends failed") from exc
            raise

    if paddle_error is not None:
        raise paddle_error
    raise RuntimeError(f"OCR backend '{requested}' is unavailable")
