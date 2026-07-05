"""Numeric Facts — structured storage for numeric data extracted from documents.

Each numeric fact has:
  - subject: what the fact is about (entity name)
  - parameter: what is being measured (e.g. "Mn content")
  - value_min, value_max: numeric range
  - unit: original unit
  - dimension: what kind of metric (concentration, mass, depth, etc.)
  - source: page, table, row provenance

Derived facts additionally store:
  - formula_name: which formula was used
  - input_fact_ids: which raw facts were inputs
  - calculation_steps: human-readable steps
"""
from __future__ import annotations

import re
import json
from dataclasses import dataclass, field, asdict
from typing import Any
from pathlib import Path


@dataclass
class NumericFact:
    """A single numeric fact extracted from a document."""
    fact_id: str
    document_id: str
    subject: str           # e.g. "ЖМК", "Cu", "Логачев"
    parameter: str         # e.g. "Mn content", "depth", "resource"
    value_min: float
    value_max: float
    value_raw: str         # original text, e.g. "27,96-29,73"
    unit_raw: str          # e.g. "%", "г/т", "м", "млн.т"
    unit_normalized: str   # e.g. "%", "g/t", "m", "kg"
    dimension: str         # "concentration", "mass", "depth", "temperature", etc.
    condition: str | None = None
    context_before: str = ""
    context_after: str = ""
    page: int | None = None
    table_id: str | None = None
    row_id: str | None = None
    extraction_method: str = "regex"  # regex, table_parser, llm, ocr
    confidence: float = 0.8
    fact_type: str = "raw_fact"  # raw_fact, derived_fact, inferred_claim


@dataclass
class DerivedFact:
    """A fact computed by the deterministic calculator."""
    derived_fact_id: str
    formula_name: str
    input_fact_ids: list[str]
    calculation_steps: list[str]
    result_min: float
    result_max: float
    unit: str
    confidence: float
    subject: str
    parameter: str


# Numeric extraction patterns (universal, no hardcoded entities)
_NUMERIC_RANGE_PATTERN = re.compile(
    r'(?P<subject>[A-Za-zА-Яа-яЁё]{2,30})\s*[=:]?\s*'
    r'(?P<val_min>\d+[.,]?\d*)\s*[-–—]\s*'
    r'(?P<val_max>\d+[.,]?\d*)\s*'
    r'(?P<unit>%|г/т|g/t|млн\.?\s*т|млрд\.?\s*т|тыс\.?\s*км|м|метров|°C|MPa|МПа|kPa|кПа|'
    r'mg/l|мг/л|g/l|г/л|час|дней|суток|A/m²|Вт|kW)?',
    re.IGNORECASE | re.UNICODE
)

_NUMERIC_SINGLE_PATTERN = re.compile(
    r'(?P<subject>[A-Za-zА-Яа-яЁё]{2,30})\s*[=:\s]\s*'
    r'(?P<value>\d+[.,]?\d*)\s*'
    r'(?P<unit>%|г/т|g/t|млн\.?\s*т|млрд\.?\s*т|тыс\.?\s*км|м|метров|°C|MPa|МПа)?',
    re.IGNORECASE | re.UNICODE
)


# Dimension classification by unit — ordered from most specific to least
# to avoid "м" matching before "млн.т" or "мг/л"
_UNIT_TO_DIMENSION = [
    ("мг/л", "concentration"), ("mg/l", "concentration"),
    ("г/л", "concentration"), ("g/l", "concentration"),
    ("г/т", "concentration"), ("g/t", "concentration"),
    ("ppm", "concentration"), ("mg/kg", "concentration"),
    ("%", "concentration"),
    ("млрд.т", "mass"), ("млрд. т", "mass"), ("billion_t", "mass"),
    ("млн.т", "mass"), ("млн. т", "mass"), ("mln_t", "mass"),
    ("тыс.км", "area"), ("тыс. км", "area"),
    ("метров", "depth"), ("метр", "depth"),
    ("°c", "temperature"),
    ("mpa", "pressure"), ("мпа", "pressure"),
    ("kpa", "pressure"), ("кпа", "pressure"),
    ("час", "duration"), ("дней", "duration"), ("суток", "duration"),
]


def _classify_dimension(unit: str) -> str:
    """Classify a unit into a dimension."""
    unit_lower = unit.strip().lower().replace(" ", "")
    for u, dim in _UNIT_TO_DIMENSION:
        u_clean = u.lower().replace(" ", "")
        if u_clean == unit_lower:
            return dim
    # Fuzzy match — check if unit contains the pattern
    for u, dim in _UNIT_TO_DIMENSION:
        u_clean = u.lower().replace(" ", "")
        if len(u_clean) >= 3 and u_clean in unit_lower:
            return dim
    # Single-char units — only match if exact
    if unit_lower == "м":
        return "depth"
    if unit_lower == "m":
        return "depth"
    return "unknown"


def _normalize_unit(unit: str) -> str:
    """Normalize unit to a canonical form."""
    unit_lower = unit.strip().lower().replace(" ", "")
    mapping = {
        "млн.т": "mln_t", "млн.т.": "mln_t", "млнт": "mln_t",
        "млрд.т": "billion_t", "млрд.т.": "billion_t",
        "г/т": "g/t", "мг/л": "mg/l", "г/л": "g/l",
        "метров": "m", "м": "m",
        "°c": "°C", "mpa": "MPa", "kpa": "kPa",
        "тыс.км": "thousand_km²",
    }
    for k, v in mapping.items():
        if k in unit_lower:
            return v
    return unit


def extract_numeric_facts(
    slices: list[dict[str, Any]],
    document_id: str,
    structured_tables: list[dict[str, Any]] | None = None,
) -> list[NumericFact]:
    """Extract structured numeric facts from slices and tables.

    Universal — works on any text with numbers and units.

    Args:
        slices: List of slice dicts with 'text', 'page_start', 'slice_id'.
        document_id: Document ID.
        structured_tables: Optional list of structured table dicts.

    Returns:
        List of NumericFact objects.
    """
    facts: list[NumericFact] = []
    fact_counter = 0
    seen_keys: set[str] = set()

    # Extract from slices
    for s in slices:
        text = s.get("text", "") or ""
        page = s.get("page_start")
        slice_id = s.get("slice_id", "")

        # Pattern 1: ranges "Mn=27,96-29,73%"
        for match in _NUMERIC_RANGE_PATTERN.finditer(text):
            subject = match.group("subject").strip()
            val_min_str = match.group("val_min").replace(",", ".")
            val_max_str = match.group("val_max").replace(",", ".")
            unit = match.group("unit") or ""

            try:
                val_min = float(val_min_str)
                val_max = float(val_max_str)
            except ValueError:
                continue

            if val_min > val_max:
                val_min, val_max = val_max, val_min

            dimension = _classify_dimension(unit)
            unit_norm = _normalize_unit(unit)

            # Get context
            start = max(0, match.start() - 40)
            end = min(len(text), match.end() + 40)
            ctx_before = text[start:match.start()].replace("\n", " ").strip()[-40:]
            ctx_after = text[match.end():end].replace("\n", " ").strip()[:40]

            # Dedup key
            key = f"{subject.lower()}|{dimension}|{val_min}|{val_max}|{unit_norm}"
            if key in seen_keys:
                continue
            seen_keys.add(key)

            fact_counter += 1
            facts.append(NumericFact(
                fact_id=f"fact-{fact_counter}",
                document_id=document_id,
                subject=subject,
                parameter=f"{subject} {dimension}",
                value_min=val_min,
                value_max=val_max,
                value_raw=f"{val_min_str}-{val_max_str}",
                unit_raw=unit,
                unit_normalized=unit_norm,
                dimension=dimension,
                context_before=ctx_before,
                context_after=ctx_after,
                page=page,
                extraction_method="regex",
                confidence=0.85,
                fact_type="raw_fact",
            ))

        # Pattern 2: single values "Mn: 27,96%"
        for match in _NUMERIC_SINGLE_PATTERN.finditer(text):
            subject = match.group("subject").strip()
            val_str = match.group("value").replace(",", ".")
            unit = match.group("unit") or ""

            try:
                val = float(val_str)
            except ValueError:
                continue

            dimension = _classify_dimension(unit)
            if dimension == "unknown":
                continue

            unit_norm = _normalize_unit(unit)
            key = f"{subject.lower()}|{dimension}|{val}|{unit_norm}"
            if key in seen_keys:
                continue
            seen_keys.add(key)

            start = max(0, match.start() - 40)
            end = min(len(text), match.end() + 40)
            ctx_before = text[start:match.start()].replace("\n", " ").strip()[-40:]
            ctx_after = text[match.end():end].replace("\n", " ").strip()[:40]

            fact_counter += 1
            facts.append(NumericFact(
                fact_id=f"fact-{fact_counter}",
                document_id=document_id,
                subject=subject,
                parameter=f"{subject} {dimension}",
                value_min=val,
                value_max=val,
                value_raw=val_str,
                unit_raw=unit,
                unit_normalized=unit_norm,
                dimension=dimension,
                context_before=ctx_before,
                context_after=ctx_after,
                page=page,
                extraction_method="regex",
                confidence=0.80,
                fact_type="raw_fact",
            ))

    # Extract from structured tables
    if structured_tables:
        for tbl in structured_tables:
            table_id = tbl.get("table_id", "")
            headers = tbl.get("headers", [])
            rows = tbl.get("rows", [])
            page = tbl.get("page")

            for row_idx, row in enumerate(rows):
                cells = row.get("cells", {})
                # First column is usually the object/subject name
                subject = ""
                for h in headers[:1]:
                    subject = str(cells.get(h, "")).strip()

                if not subject:
                    continue

                # Other columns contain parameters
                for h in headers[1:]:
                    cell_val = str(cells.get(h, "")).strip()
                    if not cell_val:
                        continue

                    # Try to parse numeric value from cell
                    range_match = re.match(r'(\d+[.,]?\d*)\s*[-–—]\s*(\d+[.,]?\d*)', cell_val)
                    single_match = re.match(r'(\d+[.,]?\d*)', cell_val)

                    if range_match:
                        val_min = float(range_match.group(1).replace(",", "."))
                        val_max = float(range_match.group(2).replace(",", "."))
                        unit = ""
                        # Try to extract unit from header or cell
                        for u in ["%", "г/т", "g/t", "млн.т", "м"]:
                            if u in h.lower() or u in cell_val.lower():
                                unit = u
                                break
                    elif single_match:
                        val_min = float(single_match.group(1).replace(",", "."))
                        val_max = val_min
                        unit = ""
                        for u in ["%", "г/т", "g/t", "млн.т", "м"]:
                            if u in h.lower() or u in cell_val.lower():
                                unit = u
                                break
                    else:
                        continue

                    dimension = _classify_dimension(unit)
                    unit_norm = _normalize_unit(unit)

                    key = f"{subject.lower()}|{h.lower()}|{val_min}|{val_max}|{unit_norm}|{table_id}"
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)

                    fact_counter += 1
                    facts.append(NumericFact(
                        fact_id=f"fact-{fact_counter}",
                        document_id=document_id,
                        subject=subject,
                        parameter=h,
                        value_min=val_min,
                        value_max=val_max,
                        value_raw=cell_val,
                        unit_raw=unit,
                        unit_normalized=unit_norm,
                        dimension=dimension,
                        context_before=f"Table: {tbl.get('caption', '')}",
                        context_after="",
                        page=page,
                        table_id=table_id,
                        row_id=f"row-{row_idx}",
                        extraction_method="table_parser",
                        confidence=0.90,
                        fact_type="raw_fact",
                    ))

    return facts


def save_numeric_facts(facts: list[NumericFact], output_path: str | Path) -> None:
    """Save numeric facts to JSON file."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = [asdict(f) for f in facts]
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_numeric_facts(input_path: str | Path) -> list[NumericFact]:
    """Load numeric facts from JSON file."""
    path = Path(input_path)
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return [NumericFact(**d) for d in data]
