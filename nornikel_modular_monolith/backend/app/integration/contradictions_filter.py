"""Contradictions filter — post-processes contradictions module output.

Problem: agent 2's contradictions module creates numeric_mismatch for ALL pairs
of numbers, even if they represent different parameters (pH vs temperature vs %).

Solution: this adapter filters contradictions using fact_normalizer:
  1. Extracts MeasurementFact from each contradiction's evidence text
  2. Only keeps numeric_mismatch where both sides have the SAME parameter type
  3. Groups related contradictions by subject + parameter
  4. Deduplicates by contradiction_signature
  5. Returns filtered + grouped result

Usage: called after contradictions.detect() in worker pipeline.
"""
from __future__ import annotations

from typing import Any

from app.integration.fact_normalizer import (
    MeasurementFact,
    build_contradiction_signature,
    extract_measurement,
    find_subject,
    get_parameter_type,
    normalize_text,
)


def filter_contradictions(items: list[dict[str, Any]], document_id: str) -> dict[str, Any]:
    """Filter and group contradictions to remove false numeric_mismatch.

    Args:
        items: List of ContradictionItem dicts from contradictions module.
        document_id: Source document ID.

    Returns:
        {
            "filtered_items": [...],  # kept contradictions
            "grouped": [...],         # grouped numeric_mismatch
            "suppressed_count": N,    # how many were removed
            "original_count": N,
            "numeric_mismatch_raw": N,
            "numeric_mismatch_kept": N,
        }
    """
    original_count = len(items)
    numeric_mismatch_raw = 0
    numeric_mismatch_kept = 0
    suppressed = 0

    kept_items: list[dict[str, Any]] = []
    grouped: list[dict[str, Any]] = []
    seen_signatures: set[str] = set()

    # Collect all numeric_mismatch for grouping
    numeric_groups: dict[str, list[dict[str, Any]]] = {}

    for item in items:
        ctype = item.get("contradiction_type", "")

        if ctype != "numeric_mismatch":
            # Keep non-numeric contradictions as-is
            kept_items.append(item)
            continue

        numeric_mismatch_raw += 1

        # Try to extract parameter info from evidence texts
        evidence_texts = item.get("evidence_texts", [])
        if not evidence_texts:
            evidence_texts = [item.get("evidence_text", ""), item.get("conflict_reason", "")]

        # Extract measurements from both sides
        measurements = []
        for et in evidence_texts:
            if et:
                m = extract_measurement(et)
                if m:
                    measurements.append(m)

        # Need at least 2 measurements to compare
        if len(measurements) < 2:
            # Can't determine if this is a real conflict — suppress
            suppressed += 1
            continue

        m_a = measurements[0]
        m_b = measurements[1]

        # Check if same parameter type
        type_a = m_a.get("type") or get_parameter_type(m_a.get("name"))
        type_b = m_b.get("type") or get_parameter_type(m_b.get("name"))

        if type_a != type_b:
            # Different parameter types (pH vs temperature) — NOT a conflict
            suppressed += 1
            continue

        if not type_a:
            # Unknown parameter type — suppress (safer)
            suppressed += 1
            continue

        # Same parameter type — check if values actually differ
        val_a = m_a.get("value", 0)
        val_b = m_b.get("value", 0)
        if abs(val_a - val_b) < 0.001:
            # Same value — not a conflict
            suppressed += 1
            continue

        # Find subject from evidence text
        subject = None
        for et in evidence_texts:
            if et:
                subject = find_subject(et)
                if subject:
                    break

        # Build contradiction signature for dedup
        sig = build_contradiction_signature(
            subject or "unknown",
            m_a.get("name") or type_a,
            val_a,
            val_b,
            m_a.get("unit"),
            m_b.get("unit"),
            document_id,
        )

        if sig in seen_signatures:
            # Duplicate conflict — suppress
            suppressed += 1
            continue

        seen_signatures.add(sig)
        numeric_mismatch_kept += 1

        # Group by subject + parameter type
        group_key = f"{normalize_text(subject or 'unknown')}|{type_a}"
        if group_key not in numeric_groups:
            numeric_groups[group_key] = {
                "contradiction_type": "numeric_mismatch",
                "parameter_name": m_a.get("name") or type_a,
                "parameter_type": type_a,
                "subject_text": subject or "unknown",
                "values": [],
                "status": "conflict_candidate",
                "severity": item.get("severity", "medium"),
                "required_review": True,
                "contradiction_signature": sig,
            }
        # Add values to group
        for m in measurements:
            numeric_groups[group_key]["values"].append({
                "value": m.get("value"),
                "unit": m.get("unit"),
                "raw": m.get("raw"),
                "page": item.get("page"),
                "slice_id": item.get("slice_id"),
                "evidence_text": (evidence_texts[0] or "")[:200] if evidence_texts else "",
            })

        # Also keep the individual item (with signature)
        item["contradiction_signature"] = sig
        item["parameter_name"] = m_a.get("name")
        item["parameter_type"] = type_a
        item["subject_text"] = subject
        kept_items.append(item)

    grouped = list(numeric_groups.values())

    return {
        "filtered_items": kept_items,
        "grouped": grouped,
        "suppressed_count": suppressed,
        "original_count": original_count,
        "numeric_mismatch_raw": numeric_mismatch_raw,
        "numeric_mismatch_kept": numeric_mismatch_kept,
    }
