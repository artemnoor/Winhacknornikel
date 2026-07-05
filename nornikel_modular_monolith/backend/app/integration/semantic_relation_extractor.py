"""Semantic Relation Extractor v3 — direction-aware + sanity-checked.

Key improvements over v2:
  1. Direction resolver: source/target determined by relation schema, not word order
  2. Semantic sanity-check: filters co-occurrence-only, weak evidence, wrong direction
  3. Confidence calibration: high only with strong evidence + correct direction + approved examples
  4. No contradicts (excluded — come from contradictions module only)
  5. ambiguous_relation_candidate for unclear direction

No keyword hardcode. All direction rules in relation_schema_data/schema.json.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any
from dataclasses import dataclass

from app.integration.relation_schema import (
    get_compatible_relation_types,
    get_relation_types,
    get_schema_stats,
    resolve_direction,
    reload_schema,
)
from app.integration.relation_learning_store import RelationLearningStore

# Relation types excluded from this extractor (come from dedicated modules)
EXCLUDED_RELATION_TYPES = {"contradicts"}

# Minimum evidence text length for different confidence levels
MIN_EVIDENCE_FOR_MEDIUM = 10
MIN_EVIDENCE_FOR_HIGH = 25
# Maximum distance for high confidence
MAX_DISTANCE_FOR_HIGH = 60


class SemanticRelationExtractor:
    def __init__(self, learning_store: RelationLearningStore | None = None) -> None:
        self.learning_store = learning_store or RelationLearningStore()
        reload_schema()  # ensure latest schema
        self.schema_version = get_schema_stats().get("version", "v3.0")
        self._last_stats: dict[str, Any] = {}

    def extract_relations(
        self,
        entities: list[dict[str, Any]],
        slices: list[dict[str, Any]],
        max_pairs_per_slice: int = 50,
    ) -> list[dict[str, Any]]:
        """Extract semantic relations with direction resolution + sanity checks."""
        # Group entities by slice
        entities_by_slice: dict[str, list[dict]] = {}
        for e in entities:
            sid = e.get("slice_id", "")
            if sid:
                entities_by_slice.setdefault(sid, []).append(e)

        slice_texts = {s.get("slice_id", ""): s.get("text", "") for s in slices}

        all_relations: list[dict[str, Any]] = []
        stats = {
            "total_pairs_evaluated": 0,
            "filtered_noise": 0,
            "filtered_incompatible": 0,
            "filtered_excluded_type": 0,
            "filtered_wrong_direction": 0,
            "filtered_weak_evidence": 0,
            "filtered_co_occurrence_only": 0,
            "ambiguous_direction": 0,
        }

        for slice_id, slice_entities in entities_by_slice.items():
            slice_text = slice_texts.get(slice_id, "")

            # Filter out rejected/noise entities
            valid_entities = []
            for e in slice_entities:
                if e.get("status") == "rejected_candidate":
                    stats["filtered_noise"] += 1
                    continue
                if e.get("entity_type") == "Unknown" and e.get("confidence", 0) < 0.5:
                    stats["filtered_noise"] += 1
                    continue
                valid_entities.append(e)

            valid_entities.sort(key=lambda e: int(e.get("start_char", 0)))
            pairs = self._generate_pairs(valid_entities, max_pairs_per_slice)

            for source, target in pairs:
                stats["total_pairs_evaluated"] += 1
                relation = self._evaluate_pair(source, target, slice_text, slice_id, stats)
                if relation:
                    all_relations.append(relation)

        self._last_stats = stats
        return all_relations

    def get_extraction_stats(self) -> dict[str, Any]:
        return getattr(self, "_last_stats", {})

    def _generate_pairs(self, entities: list[dict], max_pairs: int) -> list[tuple[dict, dict]]:
        """Generate pairs — prioritize nearby entities."""
        pairs: list[tuple[dict, dict, int]] = []
        for i, a in enumerate(entities):
            for j, b in enumerate(entities):
                if i >= j:
                    continue
                dist = abs(int(a.get("start_char", 0)) - int(b.get("start_char", 0)))
                if dist > 300:
                    continue
                pairs.append((a, b, dist))
        pairs.sort(key=lambda x: x[2])
        return [(a, b) for a, b, _ in pairs[:max_pairs]]

    def _evaluate_pair(
        self,
        entity_a: dict[str, Any],
        entity_b: dict[str, Any],
        slice_text: str,
        slice_id: str,
        stats: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Evaluate a pair with direction resolution + sanity checks."""
        a_type = entity_a.get("entity_type", "Unknown")
        b_type = entity_b.get("entity_type", "Unknown")

        # SANITY CHECK 1: Skip Unknown types
        if a_type == "Unknown" or b_type == "Unknown":
            stats["filtered_incompatible"] += 1
            return None

        # SANITY CHECK 2: Skip same entity
        if entity_a.get("entity_id") == entity_b.get("entity_id"):
            return None

        # SANITY CHECK 3: Skip overlapping spans
        s_start = int(entity_a.get("start_char", 0))
        s_end = int(entity_a.get("end_char", 0))
        t_start = int(entity_b.get("start_char", 0))
        t_end = int(entity_b.get("end_char", 0))
        if s_start < t_end and t_start < s_end:
            return None  # overlapping

        # Build context
        ctx_start = min(s_start, t_start)
        ctx_end = max(s_end, t_end)
        context_window = slice_text[max(0, ctx_start - 20):min(len(slice_text), ctx_end + 20)]
        evidence_text = slice_text[ctx_start:ctx_end].strip()
        distance = abs(s_start - t_start)

        # SANITY CHECK 4: Evidence quality — must have meaningful text between entities
        if not evidence_text or len(evidence_text) < 3:
            stats["filtered_weak_evidence"] += 1
            return None

        # SANITY CHECK 5: Not just co-occurrence — evidence must contain more than just entity names
        # Check if evidence text has connecting words (not just "A; B")
        ev_clean = evidence_text.replace(";", " ").replace("\n", " ").strip()
        ev_tokens = [t for t in ev_clean.split() if len(t) > 1]
        a_text = entity_a.get("raw_text", "").lower()
        b_text = entity_b.get("raw_text", "").lower()
        # Count tokens that are NOT part of entity names
        non_entity_tokens = [t for t in ev_tokens if t.lower() not in a_text and t.lower() not in b_text]
        if len(non_entity_tokens) < 2:
            # Evidence is just the entity names with separators — co-occurrence only
            stats["filtered_co_occurrence_only"] += 1
            return None

        # Check cache
        context_hash = hashlib.sha256(context_window.encode()).hexdigest()[:16]
        cache_key = self.learning_store.cache_key(
            document_id=entity_a.get("source_document_id", ""),
            slice_id=slice_id,
            source_entity_id=entity_a.get("entity_id", ""),
            target_entity_id=entity_b.get("entity_id", ""),
            context_hash=context_hash,
            schema_version=self.schema_version,
        )
        cached = self.learning_store.get_cached(cache_key)
        if cached:
            return cached.get("result")

        # Find compatible relation types — check BOTH directions (A→B and B→A)
        compatible_ab = [
            rt for rt in get_compatible_relation_types(a_type, b_type)
            if rt.name not in EXCLUDED_RELATION_TYPES
        ]
        compatible_ba = [
            rt for rt in get_compatible_relation_types(b_type, a_type)
            if rt.name not in EXCLUDED_RELATION_TYPES
        ]

        all_compatible = compatible_ab + compatible_ba
        if not all_compatible:
            stats["filtered_incompatible"] += 1
            return None

        # Score each compatible type
        scored: list[tuple[float, Any, dict, dict, str]] = []  # (conf, rt, source, target, direction_reason)

        for rt in compatible_ab:
            # Direction: A is source, B is target
            direction = resolve_direction(entity_a, entity_b, rt.name)
            if direction is None:
                continue
            src, tgt, reason = direction
            conf = self._score_relation(src, tgt, rt, context_window, evidence_text, distance)
            similar = self.learning_store.find_similar_examples(
                rt.name, a_type, b_type, context_window, limit=3
            )
            if similar:
                conf = min(1.0, conf + min(0.15, len(similar) * 0.05))
            scored.append((conf, rt, src, tgt, reason))

        for rt in compatible_ba:
            # Direction: B is source, A is target
            direction = resolve_direction(entity_b, entity_a, rt.name)
            if direction is None:
                continue
            src, tgt, reason = direction
            conf = self._score_relation(src, tgt, rt, context_window, evidence_text, distance)
            similar = self.learning_store.find_similar_examples(
                rt.name, b_type, a_type, context_window, limit=3
            )
            if similar:
                conf = min(1.0, conf + min(0.15, len(similar) * 0.05))
            scored.append((conf, rt, src, tgt, reason))

        if not scored:
            stats["filtered_wrong_direction"] += 1
            return None

        scored.sort(key=lambda x: -x[0])
        best_conf, best_rt, best_src, best_tgt, best_reason = scored[0]

        # Check for ambiguous direction
        is_ambiguous = False
        if len(scored) > 1:
            second_conf = scored[1][0]
            if best_conf - second_conf < 0.1 and best_conf >= 0.4:
                is_ambiguous = True
                stats["ambiguous_direction"] += 1

        if best_conf < best_rt.min_confidence:
            return None

        status = "ambiguous_relation_candidate" if is_ambiguous else "candidate"

        why = self._explain_relation(best_src, best_tgt, best_rt, best_conf, distance, evidence_text, best_reason)

        relation = {
            "source_entity_id": best_src.get("entity_id", ""),
            "target_entity_id": best_tgt.get("entity_id", ""),
            "relation_type": best_rt.name,
            "confidence": round(best_conf, 3),
            "confidence_level": self._confidence_level(best_conf, is_ambiguous),
            "evidence_text": evidence_text[:200],
            "context_window": context_window[:300],
            "distance_chars": distance,
            "source_type": best_src.get("entity_type", "Unknown"),
            "target_type": best_tgt.get("entity_type", "Unknown"),
            "source_entity": {
                "entity_id": best_src.get("entity_id", ""),
                "entity_type": best_src.get("entity_type", "Unknown"),
                "raw_text": best_src.get("raw_text", ""),
                "normalized_text": best_src.get("normalized_text", ""),
            },
            "target_entity": {
                "entity_id": best_tgt.get("entity_id", ""),
                "entity_type": best_tgt.get("entity_type", "Unknown"),
                "raw_text": best_tgt.get("raw_text", ""),
                "normalized_text": best_tgt.get("normalized_text", ""),
            },
            "status": status,
            "extraction_method": "semantic_v3",
            "direction_reason": best_reason,
            "why_this_relation": why,
            "slice_id": slice_id,
            "requires_expert_review": is_ambiguous or best_conf < 0.7,
        }

        self.learning_store.set_cached(cache_key, relation)
        return relation

    def _score_relation(self, source: dict, target: dict, rt_spec: Any, context_window: str, evidence_text: str, distance: int) -> float:
        """Score relation — calibrated, no auto-high from proximity."""
        score = 0.0

        # 1. Type match base
        score += 0.20

        # 2. Distance (capped)
        if distance < 30:
            score += 0.12
        elif distance < 60:
            score += 0.08
        elif distance < 120:
            score += 0.04
        else:
            score += 0.01

        # 3. Context richness
        ctx_tokens = len(context_window.split())
        if ctx_tokens > 15:
            score += 0.08
        elif ctx_tokens > 8:
            score += 0.04

        # 4. Entity confidence
        avg_conf = (float(source.get("confidence", 0)) + float(target.get("confidence", 0))) / 2
        score += avg_conf * 0.08

        # 5. Evidence quality — KEY for confidence calibration
        ev_len = len(evidence_text)
        if ev_len >= MIN_EVIDENCE_FOR_HIGH:
            score += 0.12
        elif ev_len >= MIN_EVIDENCE_FOR_MEDIUM:
            score += 0.06
        else:
            score += 0.02

        # 6. Evidence has connecting words (not just entity names)
        ev_clean = evidence_text.replace(";", " ").replace("\n", " ")
        ev_tokens = [t for t in ev_clean.split() if len(t) > 2]
        a_text = source.get("raw_text", "").lower()
        b_text = target.get("raw_text", "").lower()
        connector_tokens = [t for t in ev_tokens if t.lower() not in a_text and t.lower() not in b_text]
        if len(connector_tokens) >= 3:
            score += 0.05  # rich evidence with connectors

        # 7. Penalize same-type non-bidirectional
        source_type = source.get("entity_type", "Unknown")
        target_type = target.get("entity_type", "Unknown")
        if source_type == target_type and not rt_spec.bidirectional:
            if rt_spec.name != "has_stage":
                score *= 0.3

        # Cap at 0.65 without approved examples
        score = min(score, 0.65)
        return min(1.0, score)

    def _confidence_level(self, confidence: float, is_ambiguous: bool) -> str:
        if is_ambiguous:
            return "ambiguous"
        if confidence >= 0.75:
            return "high"
        if confidence >= 0.55:
            return "medium"
        return "low"

    def _explain_relation(self, source: dict, target: dict, rt_spec: Any, confidence: float, distance: int, evidence_text: str, direction_reason: str) -> str:
        parts = [
            f"{source.get('entity_type', '?')}→{target.get('entity_type', '?')} = {rt_spec.name}",
            f"direction: {direction_reason}",
            f"distance={distance}",
            f"conf={confidence:.2f}",
        ]
        if evidence_text and len(evidence_text) > 10:
            parts.append(f"evidence: '{evidence_text[:50]}'")
        return " | ".join(parts)

    def get_stats(self) -> dict[str, Any]:
        return {
            "schema": get_schema_stats(),
            "learning_store": self.learning_store.stats(),
            "schema_version": self.schema_version,
            "excluded_types": list(EXCLUDED_RELATION_TYPES),
        }
