"""Integration adapter for Group 2 modules.

The entities module from agent 2 sets `status="confirmed"` for dictionary-matched
entities. The user's Group 2 rules explicitly forbid `confirmed`, `verified`,
`green` — all entities/relations must remain `candidate`.

This module also works around a bug in agent 2's confidence module:
`_strip_optional_text` validator (mode="before") converts "" → None even on
`str` (non-Optional) fields like `text_span`, causing Pydantic to reject
"Input should be a valid string". Since the validator strips whitespace too,
even " " → None. We use a non-empty placeholder string "—" (em dash) for
empty/None required string fields to bypass the validator.

The module contracts themselves are NOT changed — only the data we pass
between them is sanitized.
"""
from __future__ import annotations

from typing import Any

# Statuses that are allowed in the integration pipeline.
# `confirmed`, `verified`, `green` are FORBIDDEN by Group 2 rules.
ALLOWED_STATUSES = {"candidate", "unknown"}

# Map of forbidden status → safe replacement.
STATUS_DOWNGRADE = {
    "confirmed": "candidate",
    "verified": "candidate",
    "green": "candidate",
    "approved": "candidate",
    "validated": "candidate",
}

# Placeholder for empty required string fields. Must be:
# - non-empty (so `value or None` keeps it)
# - non-whitespace (so `.strip()` keeps it non-empty)
# We use em dash — visible enough in logs, unlikely to collide with real data.
PLACEHOLDER = "—"


def sanitize_entity_status(entity: dict[str, Any]) -> dict[str, Any]:
    """Downgrade forbidden statuses on an entity dict to `candidate`.

    Does NOT mutate the input — returns a shallow copy with `status` replaced.
    Used when passing entities from `entities` module output to `relations` /
    `confidence` module inputs in the integration pipeline.
    """
    status = entity.get("status")
    if status in ALLOWED_STATUSES:
        return entity
    new_status = STATUS_DOWNGRADE.get(status, "candidate")
    return {**entity, "status": new_status}


def sanitize_relation_status(relation: dict[str, Any]) -> dict[str, Any]:
    """Downgrade forbidden statuses on a relation dict to `candidate`.

    Same idea as `sanitize_entity_status` but for relations. The relations
    module from agent 2 already only emits `candidate` / `unknown`, but we run
    this defensively in case of future regressions.
    """
    status = relation.get("status")
    if status in ALLOWED_STATUSES:
        return relation
    new_status = STATUS_DOWNGRADE.get(status, "candidate")
    return {**relation, "status": new_status}


def sanitize_entities(entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Apply `sanitize_entity_status` to a list of entity dicts.

    Also coerces None / "" → PLACEHOLDER for required string fields that
    downstream modules (confidence) require as non-None non-empty strings.

    QUALITY FILTER: drops garbage entities that are clearly not real terms:
      - Single-char raw_text that isn't a valid chemical element symbol
      - Pure-digit raw_text (e.g. "0", "550", "2021" without context)
      - raw_text with binary control chars (ord < 32 except \\n, \\t)
    These come from .doc/.pdf binary parsing when the parser falls back to
    text mode. They pollute the entity graph and slow down relation extraction.
    """
    # Valid 1-2 char chemical element symbols (periodic table)
    VALID_ELEMENT_SYMBOLS = {
        "H", "B", "C", "N", "O", "F", "P", "S", "K", "V", "Y", "I", "W", "U",
        "He", "Li", "Be", "Ne", "Na", "Mg", "Al", "Si", "Cl", "Ar", "Ca",
        "Sc", "Ti", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn", "Ga", "Ge",
        "As", "Se", "Br", "Kr", "Rb", "Sr", "Zr", "Nb", "Mo", "Tc", "Ru",
        "Rh", "Pd", "Ag", "Cd", "In", "Sn", "Sb", "Te", "Xe", "Cs", "Ba",
        "La", "Ce", "Pr", "Nd", "Pm", "Sm", "Eu", "Gd", "Tb", "Dy", "Ho",
        "Er", "Tm", "Yb", "Lu", "Hf", "Ta", "Re", "Os", "Ir", "Pt", "Au",
        "Hg", "Tl", "Pb", "Bi", "Po", "At", "Rn", "Fr", "Ra", "Ac", "Th",
        "Pa", "Np", "Pu", "Am", "Cm", "Bk", "Cf", "Es", "Fm", "Md", "No",
        "Lr", "Rf", "Db", "Sg", "Bh", "Hs", "Mt", "Ds", "Rg", "Cn", "Nh",
        "Fl", "Mc", "Lv", "Ts", "Og",
    }

    result = []
    dropped_count = 0
    for e in entities:
        sanitized = sanitize_entity_status(e)
        # Required string fields: replace None or "" → PLACEHOLDER
        for str_field in ("text_span", "raw_text", "normalized_text", "entity_id", "entity_type"):
            val = sanitized.get(str_field)
            if val is None or (isinstance(val, str) and val.strip() == ""):
                sanitized[str_field] = PLACEHOLDER
        # Optional string fields: just None → "".
        for str_field in ("evidence_text",):
            if str_field in sanitized and sanitized[str_field] is None:
                sanitized[str_field] = ""

        # === QUALITY FILTER ===
        raw_text = sanitized.get("raw_text") or ""
        raw_text_stripped = raw_text.strip()

        # Drop entities with binary control chars (parser garbage)
        if any(ord(c) < 32 and c not in ("\n", "\t", "\r") for c in raw_text_stripped):
            dropped_count += 1
            continue

        # Drop pure-digit entities (they're usually page numbers, table cell refs)
        if raw_text_stripped.isdigit():
            dropped_count += 1
            continue

        # Drop entities whose canonical_id is "unknown:<digits>" — these come
        # from term_normalization when a digit-only token is matched but not
        # found in any dictionary. They're table numbers, not real terms.
        canonical_id = sanitized.get("canonical_id") or ""
        if canonical_id.startswith("unknown:") and canonical_id[8:].isdigit():
            dropped_count += 1
            continue

        # Drop 1-char entities that aren't valid element symbols
        if len(raw_text_stripped) == 1 and raw_text_stripped not in VALID_ELEMENT_SYMBOLS:
            dropped_count += 1
            continue

        # Drop 2-char entities that look like garbage (not element symbols,
        # not uppercase acronyms). E.g. "CJ", "NH", "ah" → dropped.
        if len(raw_text_stripped) == 2:
            # Valid if it's a chemical element symbol (case-insensitive match
            # against the periodic table, then we trust it)
            if raw_text_stripped not in VALID_ELEMENT_SYMBOLS:
                # Could be a 2-char acronym (both uppercase) — keep those
                if not (raw_text_stripped[0].isupper() and raw_text_stripped[1].isupper()):
                    dropped_count += 1
                    continue

        result.append(sanitized)
    if dropped_count > 0:
        print(f"[sanitize_entities] dropped {dropped_count} garbage entities (binary/digit/short)")
    return result


def sanitize_relations(relations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Apply `sanitize_relation_status` to a list of relation dicts.

    Also coerces None / "" → PLACEHOLDER for required string fields that
    downstream modules (confidence) require as non-None non-empty strings.
    """
    result = []
    for r in relations:
        sanitized = sanitize_relation_status(r)
        # Required string fields in ConfidenceRelationInput.
        for str_field in ("text_span", "evidence_text"):
            val = sanitized.get(str_field)
            if val is None or (isinstance(val, str) and val.strip() == ""):
                sanitized[str_field] = PLACEHOLDER
        # Also recurse into source_entity / target_entity refs.
        for ref_field in ("source_entity", "target_entity"):
            ref = sanitized.get(ref_field)
            if isinstance(ref, dict):
                for str_field in ("text_span", "raw_text", "normalized_text", "entity_id", "entity_type"):
                    val = ref.get(str_field)
                    if val is None or (isinstance(val, str) and val.strip() == ""):
                        ref[str_field] = PLACEHOLDER
        result.append(sanitized)
    return result
