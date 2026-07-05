"""Semantic Relation Schema — loads relation type constraints from external JSON.

No keyword hardcode. Relation types and their source/target type constraints
are defined in relation_schema_data/schema.json.

How to add a new relation type:
  1. Open relation_schema_data/schema.json
  2. Add entry to "relation_types" array
  3. Save — the schema loader picks it up automatically
"""
from __future__ import annotations

import json
from pathlib import Path
from threading import RLock
from typing import Any
from dataclasses import dataclass


_DATA_DIR = Path(__file__).parent / "relation_schema_data"
_SCHEMA_CACHE: dict[str, Any] | None = None
_SCHEMA_LOCK = RLock()


@dataclass(frozen=True)
class RelationTypeSpec:
    name: str
    description: str
    source_types: list[str]
    target_types: list[str]
    min_confidence: float
    bidirectional: bool


def _load_schema() -> dict[str, Any]:
    global _SCHEMA_CACHE
    if _SCHEMA_CACHE is not None:
        return _SCHEMA_CACHE

    with _SCHEMA_LOCK:
        if _SCHEMA_CACHE is not None:
            return _SCHEMA_CACHE

        schema_file = _DATA_DIR / "schema.json"
        if not schema_file.exists():
            _SCHEMA_CACHE = {"version": "default", "relation_types": []}
            return _SCHEMA_CACHE

        try:
            _SCHEMA_CACHE = json.loads(schema_file.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"[relation_schema] Failed to load: {e}")
            _SCHEMA_CACHE = {"version": "default", "relation_types": []}

    return _SCHEMA_CACHE


def get_relation_types() -> list[RelationTypeSpec]:
    """Get all relation type specifications."""
    schema = _load_schema()
    result: list[RelationTypeSpec] = []
    for rt in schema.get("relation_types", []):
        result.append(RelationTypeSpec(
            name=rt["name"],
            description=rt.get("description", ""),
            source_types=rt.get("source_types", []),
            target_types=rt.get("target_types", []),
            min_confidence=rt.get("min_confidence", 0.5),
            bidirectional=rt.get("bidirectional", False),
        ))
    return result


def get_compatible_relation_types(source_type: str, target_type: str) -> list[RelationTypeSpec]:
    """Get relation types where source_type is in source_types AND target_type is in target_types.

    This defines DIRECTION: source must be the "owner" of the relation.
    E.g., for has_parameter: Process→Parameter is valid, Parameter→Process is NOT.
    """
    result: list[RelationTypeSpec] = []
    for rt in get_relation_types():
        source_ok = source_type in rt.source_types
        target_ok = target_type in rt.target_types
        if source_ok and target_ok:
            result.append(rt)
    return result


def resolve_direction(
    entity_a: dict,
    entity_b: dict,
    relation_type: str,
) -> tuple[dict, dict, str] | None:
    """Resolve which entity should be source vs target for a relation type.

    Returns (source_entity, target_entity, reason) or None if direction is ambiguous.

    Direction is determined by relation schema:
      - source_types: which entity types can be source
      - target_types: which entity types can be target

    E.g., for has_parameter:
      Process + Parameter → (Process, Parameter, "Process is source per schema")
      Parameter + Process → (Process, Parameter, "Process is source per schema")
      Parameter + Parameter → None (ambiguous)
    """
    rt_spec = None
    for rt in get_relation_types():
        if rt.name == relation_type:
            rt_spec = rt
            break

    if not rt_spec:
        return None

    a_type = entity_a.get("entity_type", "Unknown")
    b_type = entity_b.get("entity_type", "Unknown")

    a_is_source = a_type in rt_spec.source_types
    b_is_source = b_type in rt_spec.source_types
    a_is_target = a_type in rt_spec.target_types
    b_is_target = b_type in rt_spec.target_types

    # Case 1: A is valid source, B is valid target → A is source
    if a_is_source and b_is_target:
        return (entity_a, entity_b, f"{a_type} is source, {b_type} is target per schema")

    # Case 2: B is valid source, A is valid target → B is source
    if b_is_source and a_is_target:
        return (entity_b, entity_a, f"{b_type} is source, {a_type} is target per schema")

    # Case 3: Both could be source (same type) → ambiguous
    if a_is_source and b_is_source:
        return None  # ambiguous

    # Case 4: Neither is source → invalid
    return None


def get_schema_stats() -> dict[str, Any]:
    """Return schema statistics for debugging."""
    schema = _load_schema()
    rts = get_relation_types()
    return {
        "version": schema.get("version", "unknown"),
        "relation_type_count": len(rts),
        "relation_types": [rt.name for rt in rts],
        "data_dir": str(_DATA_DIR),
    }


def reload_schema():
    """Force reload schema from JSON (use after editing)."""
    global _SCHEMA_CACHE
    with _SCHEMA_LOCK:
        _SCHEMA_CACHE = None
    _load_schema()
