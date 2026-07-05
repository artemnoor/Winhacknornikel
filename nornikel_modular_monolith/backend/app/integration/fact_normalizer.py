"""Fact normalization layer — canonical fact structures for all modules.

Every module (contradictions, confidence, validation, graph, graph_query,
rag_gap_checker, export_to_pipeline) should use this layer to ensure
consistent fact representation.

Key concepts:
  - MeasurementFact: structured fact with subject, predicate, object (parameter+value+unit)
  - fact_key: canonical dedup key: subject|predicate|parameter_name|value|unit
  - condition_context: material, temperature, experiment (for contradiction comparison)
  - normalized subject/object: lowercase, trimmed, alias-resolved
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from hashlib import sha256


# ===== Alias maps for normalization =====

ALIASES: dict[str, list[str]] = {
    "nickel": ["ni", "никель", "nickel"],
    "copper": ["cu", "медь", "copper"],
    "cobalt": ["co", "кобальт", "cobalt"],
    "sulfur dioxide": ["so2", "so₂", "диоксид серы", "sulfur dioxide"],
    "heap leaching": ["кучное выщелачивание", "heap leach", "heap-leaching", "heap leaching"],
    "leaching": ["выщелачивание", "leach", "leaching"],
    "flotation": ["флотация", "flotation"],
    "smelting": ["плавка", "smelt", "smelting"],
    "electrowinning": ["электролиз", "electrowinning", "электровыскание"],
    "autoclave": ["автоклав", "autoclave"],
    "furnace": ["печь", "furnace"],
    "catholyte": ["католит", "catholyte"],
    "ph": ["ph", "pH", "водородный показатель"],
    "temperature": ["температура", "temperature", "temp"],
    "pressure": ["давление", "pressure"],
    "concentration": ["концентрация", "concentration"],
    "recovery": ["извлечение", "recovery"],
}

# Reverse lookup: alias → canonical
ALIAS_LOOKUP: dict[str, str] = {}
for canonical, aliases in ALIASES.items():
    for alias in aliases:
        ALIAS_LOOKUP[alias.lower().strip()] = canonical
    ALIAS_LOOKUP[canonical.lower().strip()] = canonical

# Parameter type groups — only same-type parameters can conflict
PARAMETER_TYPES: dict[str, set[str]] = {
    "acidity": {"ph"},
    "temperature": {"temperature", "temp"},
    "pressure": {"pressure"},
    "concentration": {"concentration", "conc"},
    "recovery": {"recovery", "extraction", "извлечение"},
    "duration": {"duration", "time", "время"},
    "voltage": {"voltage", "напряжение"},
}

def get_parameter_type(param_name: str | None) -> str | None:
    """Get the type group for a parameter name (e.g. 'pH' → 'acidity')."""
    if not param_name:
        return None
    key = param_name.lower().strip()
    for ptype, names in PARAMETER_TYPES.items():
        if key in names:
            return ptype
    # Also check alias lookup
    canonical = ALIAS_LOOKUP.get(key)
    if canonical:
        for ptype, names in PARAMETER_TYPES.items():
            if canonical in names:
                return ptype
    return None


# ===== Measurement extraction patterns =====
# IMPORTANT: patterns must be STRICT to avoid false positives from confidence-module
# output like "scored 100.0/100. Canonical..." being misparsed as temperature=100°C.

PH_PATTERN = re.compile(r'(?:^|\W)pH\s*[:=]?\s*(\d+[.,]?\d*)', re.IGNORECASE)
# Temperature: require explicit ° sign + C/С (Russian) — prevents "100. Canonical" false match
TEMP_PATTERN = re.compile(r'(\d+[.,]?\d*)\s*°\s*[CcСс]\b')
CONC_PATTERN = re.compile(r'(\d+[.,]?\d*)\s*(g/l|g/L|мг/л|kg/m|mol/L|моль/л|г/л)\b', re.IGNORECASE)
PRESSURE_PATTERN = re.compile(r'(\d+[.,]?\d*)\s*(MPa|МПа|atm|bar|кПа|kPa)\b', re.IGNORECASE)
RECOVERY_PATTERN = re.compile(r'(\d+[.,]?\d*)\s*%')
DURATION_PATTERN = re.compile(r'(\d+[.,]?\d*)\s*(days|дней|суток|hours|часов|часа|ч\.?)\b', re.IGNORECASE)

# Confidence-module evidence phrases — these are NOT real measurements and must be skipped
_CONFIDENCE_PHRASES = (
    "scored ",
    "auto_supported:",
    "conflict_suspected:",
    "canonical/normalized match",
    "provenance context was available",
    "confidence reason",
    "confidence=",
)


@dataclass(frozen=True)
class MeasurementFact:
    """A canonical structured fact for cross-module use."""
    fact_id: str
    subject_text: str
    subject_type: str | None = None
    subject_normalized: str | None = None
    predicate: str = "has_parameter"  # has_parameter, operates_at_condition, uses_material, etc.
    parameter_name: str | None = None
    parameter_value: float | None = None
    parameter_unit: str | None = None
    parameter_raw_value: str | None = None
    parameter_type: str | None = None  # acidity, temperature, pressure, etc.
    object_text: str | None = None
    object_type: str | None = None
    condition_context: dict[str, str] = field(default_factory=dict)  # material, temperature, etc.
    source_document_id: str | None = None
    slice_id: str | None = None
    page: int | None = None
    evidence_text: str | None = None
    status: str = "candidate"
    source_module: str | None = None
    confidence: float | None = None

    @property
    def fact_key(self) -> str:
        """Canonical dedup key: subject|predicate|parameter_name|value|unit"""
        parts = [
            self.subject_normalized or (self.subject_text or "").lower().strip(),
            self.predicate or "",
            self.parameter_name or "",
            str(self.parameter_value) if self.parameter_value is not None else "null",
            self.parameter_unit or "null",
        ]
        return "|".join(parts)

    @property
    def contradiction_group_key(self) -> str:
        """Key for grouping contradictions: subject + predicate + parameter_type"""
        return f"{self.subject_normalized or self.subject_text}|{self.predicate}|{self.parameter_type or self.parameter_name}"


def normalize_text(text: str | None) -> str:
    """Normalize text: lowercase, trim, resolve aliases."""
    if not text:
        return ""
    text = text.lower().strip()
    # Try alias resolution
    canonical = ALIAS_LOOKUP.get(text)
    if canonical:
        return canonical
    # Try partial match
    for alias, canonical_name in ALIAS_LOOKUP.items():
        if alias in text and len(alias) > 2:
            return canonical_name
    return text


def extract_measurement(text: str) -> dict[str, Any] | None:
    """Extract parameter (name, value, unit) from text.

    Returns None for confidence-module evidence text (e.g. "scored 100.0/100. Canonical...")
    to prevent false-positive measurements.
    """
    if not text:
        return None

    # Skip confidence-module evidence — these are not real measurements
    text_lower = text.lower()
    if any(phrase in text_lower for phrase in _CONFIDENCE_PHRASES):
        return None

    # pH
    m = PH_PATTERN.search(text)
    if m:
        val = float(m.group(1).replace(",", "."))
        return {"name": "pH", "value": val, "unit": None, "raw": m.group(0), "type": "acidity"}

    # Temperature
    m = TEMP_PATTERN.search(text)
    if m:
        val = float(m.group(1).replace(",", "."))
        return {"name": "temperature", "value": val, "unit": "°C", "raw": m.group(0), "type": "temperature"}

    # Concentration
    m = CONC_PATTERN.search(text)
    if m:
        val = float(m.group(1).replace(",", "."))
        return {"name": "concentration", "value": val, "unit": m.group(2), "raw": m.group(0), "type": "concentration"}

    # Pressure
    m = PRESSURE_PATTERN.search(text)
    if m:
        val = float(m.group(1).replace(",", "."))
        return {"name": "pressure", "value": val, "unit": m.group(2), "raw": m.group(0), "type": "pressure"}

    # Recovery (percentage)
    m = RECOVERY_PATTERN.search(text)
    if m:
        val = float(m.group(1).replace(",", "."))
        return {"name": "recovery", "value": val, "unit": "%", "raw": m.group(0), "type": "recovery"}

    # Duration
    m = DURATION_PATTERN.search(text)
    if m:
        val = float(m.group(1).replace(",", "."))
        return {"name": "duration", "value": val, "unit": m.group(2), "raw": m.group(0), "type": "duration"}

    return None


def extract_measurements_from_text(text: str) -> list[dict[str, Any]]:
    """Extract ALL measurements from text (not just first)."""
    results: list[dict[str, Any]] = []
    for pattern, name, unit, ptype in [
        (PH_PATTERN, "pH", None, "acidity"),
        (TEMP_PATTERN, "temperature", "°C", "temperature"),
        (CONC_PATTERN, "concentration", None, "concentration"),  # unit from match
        (PRESSURE_PATTERN, "pressure", None, "pressure"),
        (RECOVERY_PATTERN, "recovery", "%", "recovery"),
        (DURATION_PATTERN, "duration", None, "duration"),
    ]:
        for m in pattern.finditer(text):
            val = float(m.group(1).replace(",", "."))
            u = unit or (m.group(2) if m.lastindex and m.lastindex >= 2 else None)
            results.append({
                "name": name,
                "value": val,
                "unit": u,
                "raw": m.group(0),
                "type": ptype,
            })
    return results


def find_subject(text: str, query: str = "") -> str | None:
    """Find process/material subject in text."""
    text_lower = text.lower()
    query_lower = query.lower()

    processes = {
        "heap leaching": ["heap leach", "кучное выщелач"],
        "leaching": ["leach", "выщелач"],
        "flotation": ["flotation", "флотаци"],
        "smelting": ["smelt", "плавк"],
        "electrowinning": ["electrowinning", "электрол"],
    }
    for proc_name, keywords in processes.items():
        for kw in keywords:
            if kw in text_lower or kw in query_lower:
                return proc_name
    return None


def find_material(text: str, query: str = "") -> str | None:
    """Find material in text."""
    text_lower = text.lower()
    materials = {
        "nickel": ["nickel", "никел", "ni"],
        "copper": ["copper", "мед", "cu"],
        "cobalt": ["cobalt", "кобальт", "co"],
        "sulfur dioxide": ["so2", "so₂", "диоксид сер"],
    }
    for mat_name, keywords in materials.items():
        for kw in keywords:
            if kw in text_lower:
                return mat_name
    return None


def build_measurement_facts(
    texts: list[dict[str, Any]],
    document_id: str,
) -> list[MeasurementFact]:
    """Build MeasurementFact list from text fragments (slices, blocks, RAG results).

    Args:
        texts: List of {text, title, slice_id, page, ...}
        document_id: Source document ID

    Returns:
        List of MeasurementFact — one per extracted measurement
    """
    facts: list[MeasurementFact] = []
    seen_keys: set[str] = set()

    for item in texts:
        text = item.get("text", "") or item.get("matched_text", "") or ""
        title = item.get("title", "") or ""
        slice_id = item.get("slice_id")
        page = item.get("page")

        measurements = extract_measurements_from_text(f"{title} {text}")
        if not measurements:
            continue

        subject = find_subject(text, title)
        material = find_material(text)

        for m in measurements:
            subject_text = subject or "unknown"
            fact = MeasurementFact(
                fact_id=f"fact:{sha256(f'{subject_text}|{m['name']}|{m['value']}'.encode()).hexdigest()[:12]}",
                subject_text=subject_text,
                subject_type="process" if subject else "unknown",
                subject_normalized=normalize_text(subject_text),
                predicate="has_parameter",
                parameter_name=m["name"],
                parameter_value=m["value"],
                parameter_unit=m["unit"],
                parameter_raw_value=m["raw"],
                parameter_type=m["type"],
                object_text=m["raw"],
                object_type="parameter",
                condition_context={"material": material} if material else {},
                source_document_id=document_id,
                slice_id=slice_id,
                page=page,
                evidence_text=text[:300],
                status="candidate",
                source_module="fact_normalizer",
            )

            # Dedup by fact_key within same document
            if fact.fact_key in seen_keys:
                continue
            seen_keys.add(fact.fact_key)
            facts.append(fact)

    return facts


def build_contradiction_signature(
    subject: str,
    parameter_name: str,
    value_a: float,
    value_b: float,
    unit_a: str | None,
    unit_b: str | None,
    document_id: str,
) -> str:
    """Build sorted contradiction signature for dedup."""
    # Sort values to avoid A↔B and B↔A duplicates
    if value_a > value_b:
        value_a, value_b = value_b, value_a
        unit_a, unit_b = unit_b, unit_a

    parts = [
        "numeric_mismatch",
        normalize_text(subject),
        parameter_name or "",
        str(value_a),
        unit_a or "null",
        str(value_b),
        unit_b or "null",
        document_id,
    ]
    return "|".join(parts)


def facts_can_conflict(fact_a: MeasurementFact, fact_b: MeasurementFact) -> bool:
    """Check if two facts can potentially conflict (same subject + same parameter type)."""
    # Same parameter type required
    if fact_a.parameter_type != fact_b.parameter_type:
        return False
    if not fact_a.parameter_type:
        return False

    # Same subject (normalized)
    if fact_a.subject_normalized != fact_b.subject_normalized:
        return False

    # Same parameter name (or same type with different names is OK if type matches)
    if fact_a.parameter_name and fact_b.parameter_name:
        if fact_a.parameter_name.lower() != fact_b.parameter_name.lower():
            # Different parameter names but same type — still comparable
            # e.g. "temperature" vs "temp" — OK
            pass

    # Different values
    if fact_a.parameter_value is not None and fact_b.parameter_value is not None:
        if abs(fact_a.parameter_value - fact_b.parameter_value) < 0.001:
            return False  # Same value — not a conflict
        return True

    return False
