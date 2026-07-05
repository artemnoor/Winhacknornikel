"""Graph Anomaly Resolver — finds graph problems and proposes candidate edges.

Anomaly types:
  - isolated_node: node with 0 edges
  - dangling_parameter: Parameter/Property without Process
  - material_without_process: Material not used by any Process
  - result_without_condition: Result without operating conditions
  - equipment_without_process: Equipment not used by any Process
  - small_cluster: cluster of <3 nodes disconnected from main graph

For each anomaly:
  1. Find problematic node
  2. Find original document/slice context
  3. Search nearby context for possible related entities
  4. Propose candidate edge (NOT confirmed — requires expert_review)
  5. Cache result

NEVER sets green/verified/human_approved.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4

from app.modules._shared.response import build_response


# === Schemas ===

ANOMALY_TYPES = [
    "isolated_node",
    "dangling_parameter",
    "material_without_process",
    "result_without_condition",
    "equipment_without_process",
    "small_cluster",
]


class GraphAnomalyResolverService:
    def __init__(self, cache_dir: str = "/home/z/my-project/nornikel_modular_monolith/data/graph_anomaly_resolver") -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_file = self.cache_dir / "anomaly_cache.jsonl"
        self._lock = RLock()
        self._cache: dict[str, dict] = {}
        self._load_cache()

    def _load_cache(self):
        if not self.cache_file.exists():
            return
        with self._lock:
            with self.cache_file.open("r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                        key = entry.get("key")
                        if key:
                            self._cache[key] = entry
                    except Exception:
                        continue

    def _cache_key(self, document_id: str, graph_version: str, node_id: str, anomaly_type: str, context_hash: str) -> str:
        parts = [document_id, graph_version, node_id, anomaly_type, context_hash]
        return hashlib.sha256("|".join(parts).encode()).hexdigest()[:32]

    def resolve(
        self,
        entities: list[dict[str, Any]],
        relations: list[dict[str, Any]],
        slices: list[dict[str, Any]],
        document_id: str,
        max_anomalies: int = 50,
        max_candidate_edges_per_node: int = 3,
    ) -> dict[str, Any]:
        """Find graph anomalies and propose candidate edges.

        Improvements:
          - Rank by severity (high confidence isolated nodes = high severity)
          - Limit candidate edges per node
          - Deduplicate anomalies
          - Minimum evidence threshold
          - Direction resolver for candidate edges
          - Only high/medium sent to review, low stored as diagnostic
        """
        # Build adjacency
        connected_ids: set[str] = set()
        for r in relations:
            connected_ids.add(r.get("source_entity_id", ""))
            connected_ids.add(r.get("target_entity_id", ""))

        entity_map = {e.get("entity_id"): e for e in entities}
        slice_texts = {s.get("slice_id", ""): s.get("text", "") for s in slices}

        all_anomalies: list[dict[str, Any]] = []
        stats = {
            "enabled": True,
            "anomalies_found": 0,
            "isolated_nodes": 0,
            "dangling_parameters": 0,
            "materials_without_process": 0,
            "results_without_conditions": 0,
            "equipment_without_process": 0,
            "small_clusters": 0,
            "candidate_edges_proposed": 0,
            "sent_to_review": 0,
            "diagnostic_only": 0,
            "cache_hits": 0,
            "fallback_used": False,
        }

        # Collect all anomalies with severity ranking
        for entity in entities:
            eid = entity.get("entity_id", "")
            etype = entity.get("entity_type", "Unknown")
            if etype == "Unknown":
                continue
            if eid not in connected_ids:
                anomaly = self._create_anomaly(
                    entity, "isolated_node", entity_map, slice_texts, document_id,
                    max_candidate_edges_per_node
                )
                if anomaly:
                    all_anomalies.append(anomaly)
                    stats["isolated_nodes"] += 1

            if etype in ("Parameter", "Property") and not self._has_process_connection(eid, relations, entity_map):
                anomaly = self._create_anomaly(
                    entity, "dangling_parameter", entity_map, slice_texts, document_id,
                    max_candidate_edges_per_node
                )
                if anomaly:
                    all_anomalies.append(anomaly)
                    stats["dangling_parameters"] += 1

            if etype == "Material" and not self._has_process_connection(eid, relations, entity_map):
                anomaly = self._create_anomaly(
                    entity, "material_without_process", entity_map, slice_texts, document_id,
                    max_candidate_edges_per_node
                )
                if anomaly:
                    all_anomalies.append(anomaly)
                    stats["materials_without_process"] += 1

            if etype == "Result" and not self._has_condition_connection(eid, relations, entity_map):
                anomaly = self._create_anomaly(
                    entity, "result_without_condition", entity_map, slice_texts, document_id,
                    max_candidate_edges_per_node
                )
                if anomaly:
                    all_anomalies.append(anomaly)
                    stats["results_without_conditions"] += 1

            if etype == "Equipment" and not self._has_process_connection(eid, relations, entity_map):
                anomaly = self._create_anomaly(
                    entity, "equipment_without_process", entity_map, slice_texts, document_id,
                    max_candidate_edges_per_node
                )
                if anomaly:
                    all_anomalies.append(anomaly)
                    stats["equipment_without_process"] += 1

        # Deduplicate by node_id + anomaly_type
        seen: set[str] = set()
        unique_anomalies: list[dict[str, Any]] = []
        for a in all_anomalies:
            key = f"{a.get('node_id')}|{a.get('anomaly_type')}"
            if key in seen:
                continue
            seen.add(key)
            unique_anomalies.append(a)

        # Rank by severity: high confidence + no candidate edges = high severity
        for a in unique_anomalies:
            node_conf = entity_map.get(a.get("node_id", ""), {}).get("confidence", 0)
            has_candidates = len(a.get("candidate_edges", [])) > 0
            if node_conf >= 0.7 and not has_candidates:
                a["severity"] = "high"
            elif node_conf >= 0.5 or has_candidates:
                a["severity"] = "medium"
            else:
                a["severity"] = "low"

            # Only high/medium go to review
            if a["severity"] in ("high", "medium"):
                a["send_to_review"] = True
                stats["sent_to_review"] += 1
            else:
                a["send_to_review"] = False
                stats["diagnostic_only"] += 1

        # Sort: high severity first, then by node confidence
        unique_anomalies.sort(key=lambda a: (
            0 if a["severity"] == "high" else 1 if a["severity"] == "medium" else 2,
            -entity_map.get(a.get("node_id", ""), {}).get("confidence", 0)
        ))

        # Limit to top-N
        top_anomalies = unique_anomalies[:max_anomalies]

        stats["anomalies_found"] = len(unique_anomalies)
        stats["candidate_edges_proposed"] = sum(len(a.get("candidate_edges", [])) for a in top_anomalies)

        return {
            "stats": stats,
            "anomalies": top_anomalies,
            "total_anomalies_before_limit": len(unique_anomalies),
            "document_id": document_id,
        }

    def _has_process_connection(self, entity_id: str, relations: list[dict], entity_map: dict) -> bool:
        """Check if entity has a connection to a Process entity."""
        for r in relations:
            if r.get("source_entity_id") == entity_id or r.get("target_entity_id") == entity_id:
                other_id = r.get("target_entity_id") if r.get("source_entity_id") == entity_id else r.get("source_entity_id")
                other = entity_map.get(other_id, {})
                if other.get("entity_type") == "Process":
                    return True
        return False

    def _has_condition_connection(self, entity_id: str, relations: list[dict], entity_map: dict) -> bool:
        """Check if Result entity has connection to Parameter/Property/Condition."""
        for r in relations:
            if r.get("source_entity_id") == entity_id or r.get("target_entity_id") == entity_id:
                other_id = r.get("target_entity_id") if r.get("source_entity_id") == entity_id else r.get("source_entity_id")
                other = entity_map.get(other_id, {})
                if other.get("entity_type") in ("Parameter", "Property", "Condition"):
                    return True
        return False

    def _create_anomaly(
        self,
        entity: dict,
        anomaly_type: str,
        entity_map: dict,
        slice_texts: dict,
        document_id: str,
        max_candidate_edges: int = 3,
    ) -> dict[str, Any] | None:
        """Create an anomaly entry with candidate edges (direction-resolved)."""
        eid = entity.get("entity_id", "")
        etype = entity.get("entity_type", "Unknown")
        raw_text = entity.get("raw_text", "")
        slice_id = entity.get("slice_id", "")
        slice_text = slice_texts.get(slice_id, "")

        # Check cache
        context_hash = hashlib.sha256((slice_text[:200] + eid).encode()).hexdigest()[:16]
        cache_key = self._cache_key(document_id, "v1", eid, anomaly_type, context_hash)
        cached = self._cache.get(cache_key)
        if cached:
            return cached.get("result")

        # Find candidate edges — with direction resolution
        candidate_edges = self._find_candidate_edges(
            entity, entity_map, slice_texts, anomaly_type, max_candidate_edges
        )

        # Minimum evidence threshold — skip if no evidence at all
        source_text = (entity.get("source_text") or slice_text or "")
        if not source_text or len(source_text) < 10:
            return None  # not enough context

        anomaly = {
            "anomaly_id": f"anomaly-{uuid4().hex[:12]}",
            "anomaly_type": anomaly_type,
            "node_id": eid,
            "node_label": raw_text,
            "node_type": etype,
            "node_confidence": entity.get("confidence", 0),
            "reason": self._reason(anomaly_type, raw_text, etype),
            "severity": "low",  # will be set by caller
            "send_to_review": False,  # will be set by caller
            "document_id": document_id,
            "slice_id": slice_id,
            "page": entity.get("page"),
            "evidence_text": source_text[:200],
            "candidate_edges": candidate_edges,
            "requires_expert_review": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        # Cache it
        entry = {"key": cache_key, "result": anomaly}
        with self._lock:
            self._cache[cache_key] = entry
            with self.cache_file.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")

        return anomaly

    def _find_candidate_edges(
        self,
        entity: dict,
        entity_map: dict,
        slice_texts: dict,
        anomaly_type: str,
        max_edges: int = 3,
    ) -> list[dict[str, Any]]:
        """Find possible related entities with DIRECTION RESOLUTION.

        Uses resolve_direction from relation_schema to ensure correct source/target.
        """
        from app.integration.relation_schema import resolve_direction, get_compatible_relation_types

        eid = entity.get("entity_id", "")
        etype = entity.get("entity_type", "Unknown")
        slice_id = entity.get("slice_id", "")
        slice_text = slice_texts.get(slice_id, "")

        candidates: list[dict[str, Any]] = []
        seen_pairs: set[str] = set()  # dedup

        # Target types based on anomaly
        target_types_map = {
            "isolated_node": ["Process", "Material", "Parameter", "Property", "Equipment", "Result"],
            "dangling_parameter": ["Process", "Experiment"],
            "material_without_process": ["Process"],
            "result_without_condition": ["Parameter", "Property", "Condition"],
            "equipment_without_process": ["Process"],
            "small_cluster": ["Process", "Material"],
        }
        target_types = target_types_map.get(anomaly_type, [])

        for other_id, other in entity_map.items():
            if other_id == eid:
                continue
            if other.get("slice_id") != slice_id:
                continue
            other_type = other.get("entity_type", "Unknown")
            if other_type not in target_types:
                continue

            # Check distance
            dist = abs(int(entity.get("start_char", 0)) - int(other.get("start_char", 0)))
            if dist > 300:
                continue

            # Build evidence
            s = min(int(entity.get("start_char", 0)), int(other.get("start_char", 0)))
            e = max(int(entity.get("end_char", 0)), int(other.get("end_char", 0)))
            evidence = slice_text[s:e][:200].strip()

            # Minimum evidence threshold
            if len(evidence) < 5:
                continue

            # Find compatible relation types (both directions)
            compatible_ab = get_compatible_relation_types(etype, other_type)
            compatible_ba = get_compatible_relation_types(other_type, etype)

            best_rel_type = None
            best_direction_reason = None
            best_source = None
            best_target = None

            for rt in compatible_ab:
                direction = resolve_direction(entity, other, rt.name)
                if direction:
                    best_source, best_target, best_direction_reason = direction
                    best_rel_type = rt.name
                    break

            if not best_rel_type:
                for rt in compatible_ba:
                    direction = resolve_direction(other, entity, rt.name)
                    if direction:
                        best_source, best_target, best_direction_reason = direction
                        best_rel_type = rt.name
                        break

            if not best_rel_type:
                continue  # no valid direction — skip

            # Dedup
            pair_key = f"{best_source.get('entity_id')}|{best_rel_type}|{best_target.get('entity_id')}"
            if pair_key in seen_pairs:
                continue
            seen_pairs.add(pair_key)

            candidates.append({
                "relation_type": best_rel_type,
                "source_node_id": best_source.get("entity_id", ""),
                "target_node_id": best_target.get("entity_id", ""),
                "source_label": best_source.get("raw_text", ""),
                "target_label": best_target.get("raw_text", ""),
                "source_type": best_source.get("entity_type", ""),
                "target_type": best_target.get("entity_type", ""),
                "direction_reason": best_direction_reason,
                "confidence": 0.4,
                "evidence_text": evidence,
                "status": "candidate",
                "requires_expert_review": True,
            })

            if len(candidates) >= max_edges:
                break

        return candidates

    def _suggest_relation_type(self, source_type: str, target_type: str, anomaly_type: str) -> str | None:
        """Suggest relation type based on entity types + anomaly type."""
        # Process + Material → uses_material
        if (source_type == "Process" and target_type == "Material") or (source_type == "Material" and target_type == "Process"):
            return "uses_material"
        # Process + Parameter → has_parameter
        if (source_type == "Process" and target_type in ("Parameter", "Property")) or (source_type in ("Parameter", "Property") and target_type == "Process"):
            return "has_parameter"
        # Process + Equipment → uses_equipment
        if (source_type == "Process" and target_type == "Equipment") or (source_type == "Equipment" and target_type == "Process"):
            return "uses_equipment"
        # Process + Result → has_result
        if (source_type == "Process" and target_type == "Result") or (source_type == "Result" and target_type == "Process"):
            return "has_result"
        # Result + Parameter → validated_by
        if (source_type == "Result" and target_type in ("Parameter", "Property")) or (source_type in ("Parameter", "Property") and target_type == "Result"):
            return "validated_by"
        return None

    def _severity(self, anomaly_type: str, candidate_count: int) -> str:
        if anomaly_type == "isolated_node" and candidate_count == 0:
            return "high"
        if candidate_count == 0:
            return "medium"
        return "low"

    def _reason(self, anomaly_type: str, label: str, etype: str) -> str:
        reasons = {
            "isolated_node": f"'{label}' ({etype}) has no connections in the graph",
            "dangling_parameter": f"Parameter '{label}' is not connected to any Process",
            "material_without_process": f"Material '{label}' is not used by any Process",
            "result_without_condition": f"Result '{label}' has no operating conditions",
            "equipment_without_process": f"Equipment '{label}' is not used by any Process",
            "small_cluster": f"'{label}' is part of a small disconnected cluster",
        }
        return reasons.get(anomaly_type, f"Anomaly: {anomaly_type} for '{label}'")
