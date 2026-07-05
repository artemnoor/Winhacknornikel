from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .schemas import SlicerBlock, SlicerBlockInput, SlicerOptions, SlicerSlice


HEADING_RE = re.compile(r"^\s*(?:\d+(?:\.\d+)*)\s+.+$")
LIST_RE = re.compile(r"^\s*(?:[-*•]|(?:\d+[\.)]))\s+.+$")
ALL_CAPS_RE = re.compile(r"^[A-ZА-Я0-9\s,;:()\-]{8,}$")
# Top-level heading: 1. / 1.1 / 2.3.4 — NOT sub-sub-sub headings
# We only break slices on top-level headings (level <= 2) to avoid cutting
# logical units like table rows / list items that share a sub-heading.
TOP_HEADING_RE = re.compile(r"^\s*(?:\d+(?:\.\d{0,1})?)\s+\S+")
# Section-style heading like "Introduction" / "Введение" / "Results" (very short, no period)
SECTION_HEADING_RE = re.compile(r"^\s*(?:[A-ZА-Я][A-Za-zА-Яа-я\s\-]{2,40}|[A-ZА-Я]{3,})\s*$")


@dataclass(frozen=True)
class ResolvedSlicerSource:
    document_id: str
    artifact_id: str | None
    source_path: str | None
    filename: str | None
    source_kind: str
    metadata: dict[str, Any]
    blocks: list[dict[str, Any]]
    page_count: int


@dataclass(frozen=True)
class NormalizedBlock:
    block_id: str
    page_number: int
    kind: str
    text: str
    bbox: list[float] | None
    source_backend: str
    source_kind: str
    order_index: int
    confidence: float | None
    heading_level: int | None
    metadata: dict[str, Any]

    @property
    def token_count(self) -> int:
        return len(normalize_text(self.text).split())


def safe_cache_identifier(identifier: str) -> str:
    """Return a single safe path component for cache lookups.

    The original IDs remain visible in API records, but filesystem access must not
    allow values such as ``../other`` to escape configured cache roots.
    """

    value = str(identifier).strip()
    if not value:
        raise ValueError("Cache identifier must not be empty.")
    return quote(value, safe="-_.:@")


def load_cached_payload(root: Path, identifier: str) -> dict[str, Any] | None:
    try:
        safe_identifier = safe_cache_identifier(identifier)
    except ValueError:
        return None
    candidate = root / safe_identifier
    for name in ("summary.json", "parsed.json", "ocr.json"):
        path = candidate / name
        if not path.exists():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if name in {"summary.json", "parsed.json"}:
                return _hydrate_cached_payload(candidate, payload)
            return payload
        except Exception:
            return None
    return None


def _hydrate_cached_payload(candidate_root: Path, payload: dict[str, Any]) -> dict[str, Any]:
    cache_paths = payload.get("cache_paths") or {}
    for collection in ("pages", "blocks", "tables", "images"):
        if payload.get(collection):
            continue
        collection_path = cache_paths.get(collection)
        if collection_path:
            path = Path(collection_path)
        else:
            path = candidate_root / f"{collection}.jsonl"
        if not path.exists():
            continue
        payload[collection] = _load_jsonl(path)
    return payload


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                items.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return items


def resolve_cached_sources(
    *,
    document_id: str | None,
    artifact_id: str | None,
    parser_roots: list[Path],
    ocr_roots: list[Path],
) -> ResolvedSlicerSource | None:
    identifiers = [value for value in (document_id, artifact_id) if value]
    for identifier in identifiers:
        for root in parser_roots:
            payload = load_cached_payload(root, identifier)
            if payload:
                return _build_resolved_source(identifier, artifact_id, payload, "parser")
        for root in ocr_roots:
            payload = load_cached_payload(root, identifier)
            if payload:
                return _build_resolved_source(identifier, artifact_id, payload, "ocr")
    return None


def _build_resolved_source(
    document_id: str,
    artifact_id: str | None,
    payload: dict[str, Any],
    source_kind: str,
) -> ResolvedSlicerSource:
    blocks = payload.get("blocks") or []

    # === Feed parser TABLES into the slicer as synthetic blocks ===
    # Without this, table cell content (e.g. "Mn=27,96%; Ni=1,30%") is invisible
    # to entities + relations modules. We convert each table row into a text
    # block so it becomes first-class text for downstream processing.
    tables = payload.get("tables") or []
    for tbl in tables:
        page_number = tbl.get("page_number") or 1
        table_id = tbl.get("table_id") or f"table-p{page_number}"
        rows = tbl.get("rows") or []
        for row_idx, row in enumerate(rows):
            # Join cells with " | " separator to preserve tabular structure
            row_text = " | ".join(str(cell).strip() for cell in row if cell is not None)
            if row_text.strip():
                blocks.append({
                    "block_id": f"{table_id}-r{row_idx + 1}",
                    "block_type": "table_row",
                    "page_number": page_number,
                    "text": row_text,
                    "kind": "table_row",
                    "metadata": {"source_table": table_id, "row_index": row_idx},
                })

    # === Feed IMAGE ANALYSIS blocks into the slicer ===
    # Image descriptions from VLM analysis are stored in a separate cache dir.
    # We load them here so they become first-class text blocks alongside
    # regular text and table rows.
    # The image_blocks dir is populated by the worker's image_analysis stage.
    import json as _json
    document_id_for_images = payload.get("document_id") or document_id
    if document_id_for_images:
        # Try to find the image_blocks cache
        from pathlib import Path as _Path
        _data_root = _Path(payload.get("_data_root") or "/home/z/my-project/nornikel_modular_monolith/data")
        _image_blocks_path = _data_root / "image_blocks" / document_id_for_images / "blocks.json"
        if _image_blocks_path.exists():
            try:
                image_blocks = _json.loads(_image_blocks_path.read_text(encoding="utf-8"))
                blocks.extend(image_blocks)
            except Exception as e:
                print(f"[slicer] Failed to load image blocks: {e}")

    return ResolvedSlicerSource(
        document_id=document_id,
        artifact_id=payload.get("artifact_id") or artifact_id,
        source_path=payload.get("source_path"),
        filename=payload.get("filename"),
        source_kind=source_kind,
        metadata=payload.get("source_metadata") or payload.get("metadata") or {},
        blocks=blocks,
        page_count=int(payload.get("page_count") or len(payload.get("pages") or [])),
    )


def normalize_blocks(
    payload_blocks: list[SlicerBlockInput | dict[str, Any]],
    *,
    default_source_kind: str,
    default_source_backend: str,
    start_index: int = 0,
) -> list[NormalizedBlock]:
    normalized: list[NormalizedBlock] = []
    for offset, raw in enumerate(payload_blocks, start=start_index):
        item = raw if isinstance(raw, SlicerBlockInput) else SlicerBlockInput.model_validate(raw)
        block_id = item.block_id or f"block-{offset + 1}"
        page_number = item.page_number or 1
        kind = (item.kind or "text").strip().lower()
        text = normalize_text(item.text)
        source_kind = _resolve_input_field(raw, item, "source_kind", default_source_kind)
        source_backend = _resolve_input_field(raw, item, "source_backend", default_source_backend)
        metadata = dict(item.metadata)
        metadata.setdefault("source_kind", source_kind)
        metadata.setdefault("source_backend", source_backend)
        normalized.append(
            NormalizedBlock(
                block_id=block_id,
                page_number=page_number,
                kind=kind,
                text=text,
                bbox=item.bbox,
                source_backend=source_backend,
                source_kind=source_kind,
                order_index=item.order_index if item.order_index is not None else offset,
                confidence=item.confidence,
                heading_level=item.heading_level,
                metadata=metadata,
            )
        )
    return normalized


def _resolve_input_field(raw: SlicerBlockInput | dict[str, Any], item: SlicerBlockInput, field_name: str, default: str) -> str:
    if isinstance(raw, SlicerBlockInput):
        was_explicit = field_name in raw.model_fields_set
        value = getattr(raw, field_name)
    else:
        was_explicit = field_name in raw
        value = raw.get(field_name) if was_explicit else getattr(item, field_name)

    if not was_explicit or value in (None, ""):
        return default
    if hasattr(value, "value"):
        value = value.value
    normalized = str(value).strip().lower()
    return normalized or default


def normalize_text(value: str | None) -> str:
    if not value:
        return ""
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.strip() for line in value.split("\n")]
    return "\n".join(line for line in lines if line)


def is_heading(block: NormalizedBlock, options: SlicerOptions) -> bool:
    text = block.text.strip()
    if not text:
        return False
    if block.kind in {"heading", "title", "header"}:
        return True
    if block.heading_level is not None:
        return True
    if HEADING_RE.match(text):
        return True
    if ALL_CAPS_RE.match(text) and len(text.split()) <= 10:
        return True
    if len(text) <= 90 and text.endswith(":"):
        return True
    score = 0.0
    if len(text.split()) <= 8:
        score += 0.25
    if text[:1].isupper():
        score += 0.15
    if text.count(".") <= 2:
        score += 0.1
    if text.isupper():
        score += 0.25
    return score >= options.min_heading_score


def is_table(block: NormalizedBlock) -> bool:
    kind = block.kind.lower()
    if kind == "table":
        return True
    if "table" in kind:
        return True
    text = block.text
    return "|" in text and "\n" in text


def table_id_of(block: NormalizedBlock) -> str | None:
    """Return the source_table id from block metadata, or None if not a table row."""
    if not block.metadata:
        return None
    src = block.metadata.get("source_table")
    if not src:
        return None
    return str(src)


def is_list_item(block: NormalizedBlock) -> bool:
    kind = block.kind.lower()
    if kind in {"list", "list_item", "bullet"}:
        return True
    return bool(LIST_RE.match(block.text))


def slice_blocks(
    document_id: str,
    blocks: list[NormalizedBlock],
    options: SlicerOptions,
) -> tuple[list[SlicerSlice], dict[str, Any]]:
    if not blocks:
        return [], {"reason": "empty-input"}

    ordered = sorted(blocks, key=lambda item: (item.page_number, item.order_index, item.block_id))
    ordered, split_metadata = _split_oversized_blocks(ordered, options)
    # === Pre-pass: group consecutive table_row blocks that share source_table ===
    # This collapses multi-row tables into a single "virtual" block so the
    # main loop never breaks inside a table. Each group becomes one slice.
    ordered = _coalesce_table_groups(ordered)
    slices: list[list[NormalizedBlock]] = []
    current: list[NormalizedBlock] = []
    metadata: dict[str, Any] = {"boundary_reasons": [], **split_metadata}

    for block in ordered:
        if not current:
            current.append(block)
            continue

        if _should_break(current, block, options):
            metadata["boundary_reasons"].append(
                {
                    "before_block": block.block_id,
                    "page_number": block.page_number,
                    "reason": _boundary_reason(current, block, options),
                }
            )
            slices.append(current)
            current = [block]
            continue

        current.append(block)

    if current:
        slices.append(current)

    if _needs_mock_ai_fallback(ordered, slices, options):
        slices = _mock_ai_rechunk(ordered, options)
        metadata["mock_ai_used"] = True
    else:
        metadata["mock_ai_used"] = False

    final_slices = [
        _build_slice(document_id=document_id, blocks=item, slice_index=index, options=options)
        for index, item in enumerate(slices, start=1)
    ]
    metadata["slice_count"] = len(final_slices)
    metadata["average_confidence"] = (
        sum(slice_item.confidence or 0.0 for slice_item in final_slices) / len(final_slices)
        if final_slices
        else None
    )
    return final_slices, metadata


def _coalesce_table_groups(blocks: list[NormalizedBlock]) -> list[NormalizedBlock]:
    """Merge consecutive table_row blocks from the same source_table into one virtual block.

    Without this, each table row becomes its own slice because `_should_break`
    triggers `table-end` after every row. By collapsing rows into a single block
    whose text contains all rows (newline-separated, with `|` cell separators),
    we ensure the whole table lands in ONE slice. The original rows are preserved
    in `metadata["table_rows"]` so the slice builder can attach `table_data`.
    """
    result: list[NormalizedBlock] = []
    i = 0
    while i < len(blocks):
        block = blocks[i]
        tid = table_id_of(block)
        if tid is None or block.kind != "table_row":
            result.append(block)
            i += 1
            continue
        # Collect all consecutive blocks belonging to the same table_id
        group: list[NormalizedBlock] = [block]
        j = i + 1
        while j < len(blocks):
            nxt = blocks[j]
            if table_id_of(nxt) == tid and nxt.kind == "table_row":
                group.append(nxt)
                j += 1
                continue
            break
        # Build a virtual block representing the whole table
        # Each row's text is preserved; rows are joined by newline so the
        # slice's `text` field is human-readable AND parseable.
        combined_text = "\n".join(b.text for b in group if b.text)
        # Try to parse rows into a 2D structure for `table_data`.
        parsed_rows: list[list[str]] = []
        for b in group:
            cells = [c.strip() for c in b.text.split("|")]
            # Filter out trailing empty cell from leading/trailing |
            if cells and cells[0] == "":
                cells = cells[1:]
            if cells and cells[-1] == "":
                cells = cells[:-1]
            if cells:
                parsed_rows.append(cells)
        merged_metadata = dict(block.metadata)
        merged_metadata["table_rows"] = [b.model_dump() if hasattr(b, "model_dump") else b.__dict__ for b in group]
        merged_metadata["parsed_rows"] = parsed_rows
        merged_metadata["row_count"] = len(parsed_rows)
        virtual = replace(
            block,
            block_id=f"{tid}#grouped",
            kind="table",
            text=combined_text,
            metadata=merged_metadata,
        )
        result.append(virtual)
        i = j
    return result


def _should_break(current: list[NormalizedBlock], candidate: NormalizedBlock, options: SlicerOptions) -> bool:
    last = current[-1]
    # === Tables are atomic: never split inside a table ===
    # If candidate is a table (coalesced virtual block), always break before it
    # UNLESS current is empty or last is also a table from same source (rare).
    if is_table(candidate):
        return bool(current)
    # If we just added a table, break before next non-table block so the table
    # is its own slice (matches `preserve_tables_as_slices`).
    if is_table(last) and not is_table(candidate) and options.preserve_tables_as_slices:
        return True
    # Only break on TOP-LEVEL headings. Sub-headings (level >= 3) just continue
    # the current slice — this prevents cutting list items / paragraphs that
    # share a sub-heading into separate slices.
    if _is_top_heading(candidate, options):
        return True
    if _would_exceed_char_limit(current, candidate, options):
        return True
    if len(current) >= options.max_blocks_per_slice:
        return True
    # Page break only triggers a slice if we already have 6+ blocks (was 4),
    # to avoid splitting a small paragraph that spans two pages.
    if candidate.page_number > last.page_number and len(current) >= 6 and not is_list_item(candidate):
        return True
    return False


def _is_top_heading(block: NormalizedBlock, options: SlicerOptions) -> bool:
    """Only True for headings that should start a new slice.

    A block is a top heading if:
      - its kind is heading AND heading_level is None or <= 2, OR
      - it matches the section heading regex (very short, no period, capitalized)
    Sub-sub headings (level >= 3) are NOT top headings and don't break slices.
    """
    text = block.text.strip()
    if not text:
        return False
    if block.kind in {"heading", "title", "header"}:
        if block.heading_level is None or block.heading_level <= 2:
            return True
        return False
    if block.heading_level is not None:
        if block.heading_level <= 2:
            return True
        return False
    # Heading-like text patterns
    if TOP_HEADING_RE.match(text):
        return True
    if SECTION_HEADING_RE.match(text) and len(text.split()) <= 6:
        return True
    if ALL_CAPS_RE.match(text) and len(text.split()) <= 6:
        return True
    # Short text ending with colon — treat as heading only if it's standalone
    if len(text) <= 80 and text.endswith(":") and len(text.split()) <= 8:
        return True
    return False


def _would_exceed_char_limit(current: list[NormalizedBlock], candidate: NormalizedBlock, options: SlicerOptions) -> bool:
    if options.max_chars_per_slice <= 0:
        return False
    return _current_char_count(current) + _separator_len(current, candidate) + len(candidate.text) > options.max_chars_per_slice


def _separator_len(current: list[NormalizedBlock], candidate: NormalizedBlock) -> int:
    return 1 if current and candidate.text else 0


def _boundary_reason(current: list[NormalizedBlock], candidate: NormalizedBlock, options: SlicerOptions) -> str:
    last = current[-1]
    if is_table(candidate):
        return "table-start"
    if is_table(last) and not is_table(candidate):
        return "table-end"
    if _is_top_heading(candidate, options):
        return "heading-top"
    if _would_exceed_char_limit(current, candidate, options):
        return "char-limit"
    if len(current) >= options.max_blocks_per_slice:
        return "block-limit"
    if candidate.page_number > last.page_number:
        return "page-break"
    return "layout-change"


def _needs_mock_ai_fallback(
    blocks: list[NormalizedBlock],
    slices: list[list[NormalizedBlock]],
    options: SlicerOptions,
) -> bool:
    if not options.use_mock_ai_fallback:
        return False
    if len(blocks) < 8:
        return False
    if len(slices) <= 1:
        headings = sum(1 for block in blocks if block.kind in {"heading", "title"} or is_heading(block, options))
        tables = sum(1 for block in blocks if is_table(block))
        lists = sum(1 for block in blocks if is_list_item(block))
        if headings == 0 and tables == 0 and lists == 0:
            return True
        return False
    headings = sum(1 for group in slices for block in group if block.kind in {"heading", "title"} or is_heading(block, options))
    tables = sum(1 for group in slices for block in group if is_table(block))
    if headings == 0 and tables == 0:
        return True
    return False


def _mock_ai_rechunk(blocks: list[NormalizedBlock], options: SlicerOptions) -> list[list[NormalizedBlock]]:
    chunks: list[list[NormalizedBlock]] = []
    current: list[NormalizedBlock] = []
    current_tokens: set[str] = set()
    for block in blocks:
        tokens = set(normalize_text(block.text).lower().split())
        similarity = _jaccard(current_tokens, tokens) if current_tokens else 1.0
        should_split = bool(
            current
            and (
                is_heading(block, options)
                or is_table(block)
                or similarity < 0.08
                or len(current) >= options.max_blocks_per_slice
                or _would_exceed_char_limit(current, block, options)
            )
        )
        if should_split:
            chunks.append(current)
            current = [block]
            current_tokens = set(tokens)
            continue
        current.append(block)
        current_tokens |= tokens
    if current:
        chunks.append(current)
    return chunks


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / max(1, len(left | right))


def _current_char_count(blocks: list[NormalizedBlock]) -> int:
    if not blocks:
        return 0
    return sum(len(block.text) for block in blocks) + max(0, len(blocks) - 1)


def _split_oversized_blocks(
    blocks: list[NormalizedBlock],
    options: SlicerOptions,
) -> tuple[list[NormalizedBlock], dict[str, Any]]:
    max_chars = options.max_chars_per_slice
    if max_chars <= 0:
        return blocks, {"split_blocks_count": 0}

    result: list[NormalizedBlock] = []
    split_count = 0
    for block in blocks:
        # === Never split a table block — let it exceed the char limit ===
        # Tables are atomic; splitting them destroys their structure.
        if is_table(block) or block.kind == "table":
            result.append(block)
            continue
        if len(block.text) <= max_chars or not block.text:
            result.append(block)
            continue
        parts = _split_text_by_chars(block.text, max_chars)
        if len(parts) <= 1:
            result.append(block)
            continue
        split_count += 1
        for part_index, part in enumerate(parts, start=1):
            metadata = dict(block.metadata)
            metadata.update(
                {
                    "split_from_block_id": block.block_id,
                    "split_part": part_index,
                    "split_parts_total": len(parts),
                }
            )
            result.append(
                replace(
                    block,
                    block_id=f"{block.block_id}#part-{part_index}",
                    text=part,
                    order_index=block.order_index,
                    metadata=metadata,
                )
            )
    return result, {"split_blocks_count": split_count}


def _split_text_by_chars(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]

    parts: list[str] = []
    current = ""
    paragraphs = [part.strip() for part in re.split(r"\n{2,}|\n", text) if part.strip()]
    for paragraph in paragraphs:
        if len(paragraph) > max_chars:
            chunks = _split_long_segment(paragraph, max_chars)
        else:
            chunks = [paragraph]
        for chunk in chunks:
            candidate = chunk if not current else f"{current}\n{chunk}"
            if len(candidate) <= max_chars:
                current = candidate
                continue
            if current:
                parts.append(current)
            current = chunk
    if current:
        parts.append(current)
    return parts


def _split_long_segment(segment: str, max_chars: int) -> list[str]:
    words = re.findall(r"\S+", segment)
    if not words:
        return []
    chunks: list[str] = []
    current = ""
    for word in words:
        if len(word) > max_chars:
            if current:
                chunks.append(current)
                current = ""
            chunks.extend(word[index : index + max_chars] for index in range(0, len(word), max_chars))
            continue
        candidate = word if not current else f"{current} {word}"
        if len(candidate) <= max_chars:
            current = candidate
            continue
        chunks.append(current)
        current = word
    if current:
        chunks.append(current)
    return chunks


def _build_slice(
    *,
    document_id: str,
    blocks: list[NormalizedBlock],
    slice_index: int,
    options: SlicerOptions,
) -> SlicerSlice:
    title = _extract_title(blocks, options)
    slice_type = _infer_slice_type(blocks, options)
    block_ids = [block.block_id for block in blocks]
    text = "\n".join(block.text for block in blocks if block.text)
    page_numbers = [block.page_number for block in blocks]
    confidence = _estimate_confidence(blocks, slice_type, options)
    # === Build table_data when this slice contains a coalesced table ===
    table_data: dict[str, Any] | None = None
    for block in blocks:
        rows = block.metadata.get("parsed_rows") if block.metadata else None
        if rows and isinstance(rows, list) and rows:
            tid = block.metadata.get("source_table") or block.block_id
            # First row is treated as header if it has the same column count
            # as the body rows and looks like a header (short text, no numbers
            # in every cell).
            header = rows[0] if len(rows) > 1 else []
            body = rows[1:] if len(rows) > 1 else rows
            table_data = {
                "table_id": tid,
                "row_count": len(rows),
                "col_count": max((len(r) for r in rows), default=0),
                "header": header,
                "rows": body,
                "all_rows": rows,
            }
            break
    return SlicerSlice(
        document_id=document_id,
        slice_index=slice_index,
        title=title,
        slice_type=slice_type,
        page_start=min(page_numbers),
        page_end=max(page_numbers),
        block_ids=block_ids,
        blocks=[_block_to_dict(block) for block in blocks],
        text=text,
        confidence=confidence,
        source_kinds=sorted({block.source_kind for block in blocks}),
        source_backends=sorted({block.source_backend for block in blocks}),
        table_data=table_data,
    )


def _extract_title(blocks: list[NormalizedBlock], options: SlicerOptions) -> str:
    if not blocks:
        return "Untitled slice"
    first = blocks[0]
    if is_heading(first, options):
        return first.text[:120]
    for block in blocks:
        if is_heading(block, options):
            return block.text[:120]
    return (first.text or "Untitled slice")[:120]


def _infer_slice_type(blocks: list[NormalizedBlock], options: SlicerOptions) -> str:
    if any(is_table(block) for block in blocks):
        if all(is_table(block) for block in blocks):
            return "table"
        return "mixed-table"
    if all(is_list_item(block) for block in blocks):
        return "list"
    if any(is_heading(block, options) for block in blocks):
        return "section"
    return "paragraph"


def _estimate_confidence(blocks: list[NormalizedBlock], slice_type: str, options: SlicerOptions) -> float:
    score = 0.55
    if any(is_heading(block, options) for block in blocks):
        score += 0.18
    if slice_type == "table":
        score += 0.15
    if slice_type == "list":
        score += 0.12
    if len({block.source_backend for block in blocks}) == 1:
        score += 0.05
    if len({block.page_number for block in blocks}) == 1:
        score += 0.04
    if len(blocks) > 8:
        score -= 0.05
    return max(0.3, min(score, 0.98))


def _block_to_dict(block: NormalizedBlock) -> dict[str, Any]:
    return SlicerBlock(
        block_id=block.block_id,
        page_number=block.page_number,
        kind=block.kind,
        text=block.text,
        bbox=block.bbox,
        source_backend=block.source_backend,
        source_kind=block.source_kind,
        order_index=block.order_index,
        confidence=block.confidence,
        heading_level=block.heading_level,
        metadata=block.metadata,
    ).model_dump(mode="json")
