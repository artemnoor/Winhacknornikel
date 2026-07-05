from __future__ import annotations

import importlib.util
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Any

from .schemas import ParserBlock, ParserImage, ParserPage, ParserTable


_TABLES_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="parser-tables")


def _module_available(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def _decode_text_bytes(data: bytes) -> str:
    for encoding in ("utf-8", "utf-8-sig", "cp1251", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _empty_timings() -> dict[str, float]:
    return {
        "text_blocks": 0.0,
        "tables": 0.0,
        "images": 0.0,
    }


@dataclass
class ParsedArtifact:
    backend: str
    pages: list[ParserPage]
    blocks: list[ParserBlock]
    tables: list[ParserTable]
    images: list[ParserImage]
    timings: dict[str, float]
    warnings: list[str]


def parse_local_file(
    path: Path,
    *,
    extract_blocks: bool = True,
    extract_tables: bool = True,
    extract_images: bool = True,
    prefer_optional_backends: bool = True,
    max_pages: int | None = None,
    table_timeout_seconds: float = 12.0,
    filename_hint: str | None = None,
) -> ParsedArtifact:
    suffix = path.suffix.lower()
    # Storage modules save content as "content.bin" (no extension). If the path's
    # suffix is empty or ".bin", fall back to the filename hint (from metadata.json)
    # to detect the actual file type. Without this, a PDF stored as content.bin
    # would be dispatched to the text parser and silently degraded to a 1-page
    # garbled text dump.
    if suffix in {"", ".bin"} and filename_hint:
        suffix = Path(filename_hint).suffix.lower()

    if suffix == ".pdf":
        return _parse_pdf(
            path,
            extract_blocks=extract_blocks,
            extract_tables=extract_tables,
            extract_images=extract_images,
            prefer_optional_backends=prefer_optional_backends,
            max_pages=max_pages,
            table_timeout_seconds=table_timeout_seconds,
        )
    if suffix == ".docx":
        return _parse_docx(path, extract_blocks=extract_blocks, extract_tables=extract_tables, extract_images=extract_images)
    if suffix == ".doc":
        # Legacy .doc (Word 97-2003) — not supported by python-docx.
        # Use antiword (CLI) which is pre-installed. Falls back to text parser
        # if antiword is not available or fails.
        return _parse_doc_legacy(path, extract_blocks=extract_blocks)
    if suffix in {".xlsx", ".xlsm", ".xls"}:
        return _parse_xlsx(path, extract_blocks=extract_blocks, extract_tables=extract_tables, extract_images=extract_images)
    return _parse_text(path, path.read_bytes(), extract_blocks=extract_blocks)


def _parse_doc_legacy(path: Path, *, extract_blocks: bool = True) -> ParsedArtifact:
    """Parse legacy .doc (Word 97-2003) files using antiword (CLI tool).

    antiword is a lightweight C tool that extracts text from .doc files.
    It's pre-installed on most Linux systems. Falls back to text parser
    if antiword is unavailable.

    Why not python-docx? python-docx only supports .docx (OOXML format),
    NOT the legacy .doc binary format. Without antiword, the parser would
    read raw binary bytes as text → garbage entities like '0', 'h', 'O'.
    """
    import shutil
    import subprocess

    blocks: list[ParserBlock] = []
    timings = _empty_timings()
    start = perf_counter()

    antiword_path = shutil.which("antiword")
    if antiword_path is None:
        # Fallback: try catdoc
        antiword_path = shutil.which("catdoc")

    if antiword_path is None:
        # No .doc parser available — fall back to text parser with a warning
        text = _decode_text_bytes(path.read_bytes())
        # Filter out binary garbage (control chars except newline/tab)
        text = "".join(c for c in text if c == "\n" or c == "\t" or (ord(c) >= 32 and ord(c) < 127) or ord(c) >= 160)
        pages = [ParserPage(page_number=1, text=text, blocks=[])]
        return ParsedArtifact(
            backend="text_fallback_no_antiword",
            pages=pages,
            blocks=blocks,
            tables=[],
            images=[],
            timings={**timings, "total_seconds": perf_counter() - start},
            warnings=["antiword/catdoc not installed — .doc parsed as text (may contain garbage)"],
        )

    try:
        # Run antiword to extract text
        result = subprocess.run(
            [antiword_path, "-m", "UTF-8.txt", str(path)],
            capture_output=True,
            timeout=30,
        )
        text = result.stdout.decode("utf-8", errors="replace")
        if not text.strip() and result.stderr:
            # antiword failed silently — fall back
            raise RuntimeError(f"antiword returned empty: {result.stderr.decode('utf-8', errors='replace')[:200]}")
    except Exception as e:
        # Fall back to text parser
        text = _decode_text_bytes(path.read_bytes())
        text = "".join(c for c in text if c == "\n" or c == "\t" or (ord(c) >= 32 and ord(c) < 127) or ord(c) >= 160)
        pages = [ParserPage(page_number=1, text=text, blocks=[])]
        return ParsedArtifact(
            backend="text_fallback_error",
            pages=pages,
            blocks=blocks,
            tables=[],
            images=[],
            timings={**timings, "total_seconds": perf_counter() - start},
            warnings=[f"antiword failed ({e}), fell back to text parser"],
        )

    # Split text into pages by form feed or just use 1 page
    page_texts = text.split("\f") if "\f" in text else [text]
    pages = []
    for i, page_text in enumerate(page_texts, start=1):
        page_blocks: list[ParserBlock] = []
        if extract_blocks:
            for para in page_text.split("\n\n"):
                para = para.strip()
                if para:
                    page_blocks.append(
                        ParserBlock(
                            block_id=f"p{i}-b{len(page_blocks) + 1}",
                            block_type="paragraph",
                            page_number=i,
                            text=para,
                            bbox=None,
                        )
                    )
        pages.append(ParserPage(page_number=i, text=page_text, blocks=page_blocks))
        blocks.extend(page_blocks)

    return ParsedArtifact(
        backend="antiword",
        pages=pages,
        blocks=blocks,
        tables=[],
        images=[],
        timings={**timings, "total_seconds": perf_counter() - start},
        warnings=[],
    )


def _parse_text(path: Path, content: bytes, *, extract_blocks: bool = True) -> ParsedArtifact:
    text = _decode_text_bytes(content)
    blocks: list[ParserBlock] = []
    timings = _empty_timings()
    start = perf_counter()
    if extract_blocks:
        for index, line in enumerate(text.splitlines() or [text], start=1):
            if not line.strip():
                continue
            blocks.append(
                ParserBlock(
                    block_id=f"{path.stem}-b{index}",
                    page_number=1,
                    text=line,
                    kind="text",
                    source_backend="text",
                )
            )
    timings["text_blocks"] = perf_counter() - start

    page = ParserPage(
        page_number=1,
        text=text,
        text_length=len(text),
        block_count=len(blocks),
        table_count=0,
        image_count=0,
        block_ids=[block.block_id for block in blocks],
        table_ids=[],
        image_ids=[],
    )
    return ParsedArtifact(backend="text", pages=[page], blocks=blocks, tables=[], images=[], timings=timings, warnings=[])


def _parse_pdf(
    path: Path,
    *,
    extract_blocks: bool,
    extract_tables: bool,
    extract_images: bool,
    prefer_optional_backends: bool,
    max_pages: int | None,
    table_timeout_seconds: float,
) -> ParsedArtifact:
    if not prefer_optional_backends or not _module_available("fitz"):
        return _parse_text(path, path.read_bytes(), extract_blocks=extract_blocks)

    import fitz  # type: ignore

    timings = _empty_timings()
    warnings: list[str] = []
    pages_by_number: dict[int, dict[str, Any]] = {}
    blocks: list[ParserBlock] = []
    tables: list[ParserTable] = []
    images: list[ParserImage] = []

    content = path.read_bytes()
    document = fitz.open(stream=content, filetype="pdf")
    try:
        text_start = perf_counter()
        for page_index in range(document.page_count):
            page = document.load_page(page_index)
            page_number = page_index + 1
            if max_pages is not None and page_number > max_pages:
                break
            page_text = page.get_text("text") or ""
            pages_by_number[page_number] = {
                "page_number": page_number,
                "text": page_text,
                "text_length": len(page_text),
                "block_count": 0,
                "table_count": 0,
                "image_count": 0,
                "block_ids": [],
                "table_ids": [],
                "image_ids": [],
                "width": float(page.rect.width),
                "height": float(page.rect.height),
            }
            if extract_blocks:
                for block_index, block in enumerate(page.get_text("blocks"), start=1):
                    block_text = (block[4] or "").strip()
                    if not block_text:
                        continue
                    page_block = ParserBlock(
                        block_id=f"{path.stem}-p{page_number}-b{block_index}",
                        page_number=page_number,
                        text=block_text,
                        bbox=[float(block[0]), float(block[1]), float(block[2]), float(block[3])],
                        kind="text",
                        source_backend="pymupdf",
                    )
                    blocks.append(page_block)
                    page_data = pages_by_number[page_number]
                    page_data["block_ids"].append(page_block.block_id)
                    page_data["block_count"] += 1
        timings["text_blocks"] = perf_counter() - text_start

        if extract_images:
            images_start = perf_counter()
            for page_index in range(document.page_count):
                page = document.load_page(page_index)
                page_number = page_index + 1
                if max_pages is not None and page_number > max_pages:
                    break
                page_data = pages_by_number.setdefault(
                    page_number,
                    {
                        "page_number": page_number,
                        "text": "",
                        "text_length": 0,
                        "block_count": 0,
                        "table_count": 0,
                        "image_count": 0,
                        "block_ids": [],
                        "table_ids": [],
                        "image_ids": [],
                        "width": float(page.rect.width),
                        "height": float(page.rect.height),
                    },
                )
                for image_index, image in enumerate(page.get_images(full=True), start=1):
                    page_image = ParserImage(
                        image_id=f"{path.stem}-p{page_number}-i{image_index}",
                        page_number=page_number,
                        name=str(image[0]),
                        width=int(image[2]) if len(image) > 2 and image[2] else None,
                        height=int(image[3]) if len(image) > 3 and image[3] else None,
                        source_backend="pymupdf",
                    )
                    images.append(page_image)
                    page_data["image_ids"].append(page_image.image_id)
                    page_data["image_count"] += 1
            timings["images"] = perf_counter() - images_start

        if extract_tables and _module_available("pdfplumber"):
            tables_start = perf_counter()
            table_tables, table_warnings = _extract_pdf_tables_with_timeout(
                path,
                page_numbers=list(pages_by_number.keys()),
                max_pages=max_pages,
                timeout_seconds=table_timeout_seconds,
            )
            tables = table_tables
            if table_warnings:
                warnings.extend(table_warnings)
            else:
                for table in tables:
                    page_data = pages_by_number.setdefault(
                        table.page_number,
                        {
                            "page_number": table.page_number,
                            "text": "",
                            "text_length": 0,
                            "block_count": 0,
                            "table_count": 0,
                            "image_count": 0,
                            "block_ids": [],
                            "table_ids": [],
                            "image_ids": [],
                            "width": None,
                            "height": None,
                        },
                    )
                    page_data["table_ids"].append(table.table_id)
                    page_data["table_count"] += 1
            timings["tables"] = perf_counter() - tables_start
        elif extract_tables:
            warnings.append("pdfplumber is unavailable; table extraction was skipped.")
            timings["tables"] = 0.0
        else:
            timings["tables"] = 0.0

        pages = [
            ParserPage(
                page_number=page_number,
                text=page_data["text"],
                text_length=page_data["text_length"],
                block_count=page_data["block_count"],
                table_count=page_data["table_count"],
                image_count=page_data["image_count"],
                block_ids=list(page_data["block_ids"]),
                table_ids=list(page_data["table_ids"]),
                image_ids=list(page_data["image_ids"]),
                width=page_data["width"],
                height=page_data["height"],
            )
            for page_number, page_data in sorted(pages_by_number.items())
        ]
        backend = "pymupdf+pdfplumber" if extract_tables and _module_available("pdfplumber") else "pymupdf"
        return ParsedArtifact(
            backend=backend,
            pages=pages,
            blocks=blocks,
            tables=tables,
            images=images,
            timings=timings,
            warnings=warnings,
        )
    finally:
        document.close()


def _extract_pdf_tables_with_timeout(
    path: Path,
    *,
    page_numbers: list[int],
    max_pages: int | None,
    timeout_seconds: float,
) -> tuple[list[ParserTable], list[str]]:
    if timeout_seconds <= 0:
        timeout_seconds = 0.001

    future = _TABLES_EXECUTOR.submit(_extract_pdf_tables, path, page_numbers=page_numbers, max_pages=max_pages)
    try:
        return future.result(timeout=timeout_seconds), []
    except FutureTimeoutError:
        return [], [f"pdfplumber table extraction timed out after {timeout_seconds:.2f}s"]
    except Exception as exc:  # pragma: no cover - defensive fallback
        return [], [f"pdfplumber table extraction failed: {exc}"]


def _extract_pdf_tables(
    path: Path,
    *,
    page_numbers: list[int],
    max_pages: int | None,
) -> list[ParserTable]:
    import pdfplumber  # type: ignore

    tables: list[ParserTable] = []
    with pdfplumber.open(str(path)) as pdf:
        total_pages = len(pdf.pages)
        for page_number in page_numbers:
            if max_pages is not None and page_number > max_pages:
                continue
            if page_number > total_pages:
                continue
            page = pdf.pages[page_number - 1]
            extracted_tables = page.extract_tables() or []
            for table_index, table_rows in enumerate(extracted_tables, start=1):
                tables.append(
                    ParserTable(
                        table_id=f"{path.stem}-p{page_number}-t{table_index}",
                        page_number=page_number,
                        rows=[[cell or "" for cell in row] for row in table_rows],
                        source_backend="pdfplumber",
                    )
                )
    return tables


def _parse_docx(
    path: Path,
    *,
    extract_blocks: bool,
    extract_tables: bool,
    extract_images: bool,
) -> ParsedArtifact:
    if not _module_available("docx"):
        return _parse_text(path, path.read_bytes(), extract_blocks=extract_blocks)

    from docx import Document  # type: ignore

    timings = _empty_timings()
    start = perf_counter()
    document = Document(str(path))
    text_parts = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
    blocks: list[ParserBlock] = []
    for index, paragraph in enumerate(text_parts, start=1):
        if extract_blocks:
            blocks.append(
                ParserBlock(
                    block_id=f"{path.stem}-b{index}",
                    page_number=1,
                    text=paragraph,
                    kind="paragraph",
                    source_backend="python-docx",
                )
            )

    tables: list[ParserTable] = []
    if extract_tables:
        for table_index, table in enumerate(document.tables, start=1):
            rows: list[list[str]] = []
            for row in table.rows:
                rows.append([cell.text for cell in row.cells])
            tables.append(
                ParserTable(
                    table_id=f"{path.stem}-t{table_index}",
                    page_number=1,
                    rows=rows,
                    source_backend="python-docx",
                )
            )
    timings["text_blocks"] = perf_counter() - start

    page = ParserPage(
        page_number=1,
        text="\n".join(text_parts),
        text_length=len("\n".join(text_parts)),
        block_count=len(blocks),
        table_count=len(tables),
        image_count=0,
        block_ids=[block.block_id for block in blocks],
        table_ids=[table.table_id for table in tables],
        image_ids=[],
    )
    return ParsedArtifact(
        backend="python-docx",
        pages=[page],
        blocks=blocks,
        tables=tables,
        images=[],
        timings=timings,
        warnings=[],
    )


def _parse_xlsx(
    path: Path,
    *,
    extract_blocks: bool,
    extract_tables: bool,
    extract_images: bool,
) -> ParsedArtifact:
    if _module_available("openpyxl"):
        from openpyxl import load_workbook  # type: ignore

        timings = _empty_timings()
        start = perf_counter()
        workbook = load_workbook(str(path), data_only=True, read_only=True)
        pages: list[ParserPage] = []
        blocks: list[ParserBlock] = []
        tables: list[ParserTable] = []
        images: list[ParserImage] = []
        try:
            for sheet_index, sheet in enumerate(workbook.worksheets, start=1):
                text_lines: list[str] = []
                page_block_ids: list[str] = []
                page_table_ids: list[str] = []
                for row_index, row in enumerate(sheet.iter_rows(values_only=True), start=1):
                    cell_values = ["" if cell is None else str(cell) for cell in row]
                    line = "\t".join(cell_values)
                    text_lines.append(line)
                    if extract_blocks and line.strip():
                        block = ParserBlock(
                            block_id=f"{path.stem}-s{sheet_index}-b{row_index}",
                            page_number=sheet_index,
                            text=line,
                            kind="row",
                            source_backend="openpyxl",
                        )
                        blocks.append(block)
                        page_block_ids.append(block.block_id)
                    if extract_tables and any(cell_values):
                        table = ParserTable(
                            table_id=f"{path.stem}-s{sheet_index}-t{row_index}",
                            page_number=sheet_index,
                            rows=[cell_values],
                            source_backend="openpyxl",
                        )
                        tables.append(table)
                        page_table_ids.append(table.table_id)
                pages.append(
                    ParserPage(
                        page_number=sheet_index,
                        text="\n".join(text_lines),
                        text_length=len("\n".join(text_lines)),
                        block_count=len(page_block_ids),
                        table_count=len(page_table_ids),
                        image_count=0,
                        block_ids=page_block_ids,
                        table_ids=page_table_ids,
                        image_ids=[],
                    )
                )
        finally:
            workbook.close()
        timings["text_blocks"] = perf_counter() - start
        return ParsedArtifact(
            backend="openpyxl",
            pages=pages,
            blocks=blocks,
            tables=tables,
            images=images,
            timings=timings,
            warnings=[],
        )

    return _parse_text(path, path.read_bytes(), extract_blocks=extract_blocks)
