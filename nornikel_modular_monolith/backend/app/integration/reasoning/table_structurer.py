"""Table Structurer — converts raw table rows into structured data with headers.

Raw tables from the parser are flat: rows = [[cell1, cell2, ...], ...]
This module:
  1. Detects header row (first row with text labels, not numbers)
  2. Maps each row to an object (first column) + parameters (other columns)
  3. Extracts numeric values from cells
  4. Stores row-level provenance (page, table_id, row_id)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from typing import Any


@dataclass
class StructuredTable:
    """A table with detected headers and row-level cell mapping."""
    table_id: str
    page: int
    caption: str = ""
    headers: list[str] = field(default_factory=list)
    rows: list[dict[str, Any]] = field(default_factory=lambda: [])
    source_backend: str = ""


def structure_tables(raw_tables: list[dict[str, Any]], document_id: str) -> list[StructuredTable]:
    """Convert raw table data into structured tables with headers.

    Universal — works on any table with a header row.

    Args:
        raw_tables: List of {table_id, page_number, rows: [[cell, ...], ...]}
        document_id: Document ID.

    Returns:
        List of StructuredTable objects.
    """
    structured: list[StructuredTable] = []

    for tbl in raw_tables:
        table_id = tbl.get("table_id") or f"table-p{tbl.get('page_number', 1)}"
        page = tbl.get("page_number") or 1
        raw_rows = tbl.get("rows") or []

        if not raw_rows:
            continue

        # Step 1: Detect header row
        header_idx = _detect_header_row(raw_rows)
        if header_idx is None:
            # No clear header — generate generic headers
            max_cols = max(len(r) for r in raw_rows) if raw_rows else 0
            headers = [f"col_{i+1}" for i in range(max_cols)]
            data_rows = raw_rows
        else:
            headers = [str(c).strip() for c in raw_rows[header_idx]]
            data_rows = raw_rows[header_idx + 1:]

        # Step 2: Build structured rows
        structured_rows: list[dict[str, Any]] = []
        for row_idx, row in enumerate(data_rows):
            cells: dict[str, Any] = {}
            for col_idx, cell in enumerate(row):
                header = headers[col_idx] if col_idx < len(headers) else f"col_{col_idx+1}"
                cells[header] = str(cell).strip() if cell is not None else ""

            # Skip empty rows
            if all(not v for v in cells.values()):
                continue

            structured_rows.append({
                "row_id": f"{table_id}-r{row_idx + 1}",
                "cells": cells,
            })

        structured.append(StructuredTable(
            table_id=table_id,
            page=page,
            headers=headers,
            rows=structured_rows,
            source_backend=tbl.get("source_backend", ""),
        ))

    return structured


def _detect_header_row(rows: list[list[str]]) -> int | None:
    """Detect which row is the header.

    Heuristic: the first row where most cells contain text (not numbers)
    and at least 2 cells are non-empty.
    """
    for idx, row in enumerate(rows[:3]):  # check first 3 rows
        non_empty = sum(1 for c in row if c and str(c).strip())
        if non_empty < 2:
            continue

        text_cells = 0
        num_cells = 0
        for cell in row:
            cell_str = str(cell).strip()
            if not cell_str:
                continue
            # Check if it's a number
            if re.match(r'^[\d.,\-–—\s]+$', cell_str):
                num_cells += 1
            else:
                text_cells += 1

        # Header row: more text cells than numeric cells
        if text_cells >= 2 and text_cells >= num_cells:
            return idx

    return None


def structured_table_to_dict(table: StructuredTable) -> dict[str, Any]:
    """Convert StructuredTable to dict for JSON serialization."""
    return asdict(table)


def format_table_as_comparison(table: StructuredTable) -> str:
    """Format a structured table as a comparison table for the LLM context.

    Output format:
      Object | Parameter1 | Parameter2 | ...
      ЖМК    | 27,96%     | 1,30%      | ...
      КМК    | 20-22%     | 0,4-0,5%   | ...
    """
    if not table.headers or not table.rows:
        return ""

    lines = []
    # Header line
    lines.append(" | ".join(table.headers))

    # Separator
    lines.append(" | ".join(["---"] * len(table.headers)))

    # Data rows
    for row in table.rows:
        cells = row.get("cells", {})
        values = [str(cells.get(h, "")) for h in table.headers]
        lines.append(" | ".join(values))

    return "\n".join(lines)
