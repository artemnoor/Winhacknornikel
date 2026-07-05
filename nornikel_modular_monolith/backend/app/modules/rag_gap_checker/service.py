"""Service for rag_gap_checker — v2 with smart matching.

Key improvements over v1:
  1. Multi-factor matching: text overlap + normalized text + candidate terms + numbers + aliases
  2. Relation signature for dedup: relation_type|source|target|value|unit|doc_id
  3. Number + unit extraction from RAG text (pH 2.5, 80°C, 150 g/L)
  4. Entity type hints: source should be process/experiment, not material
  5. Ambiguous candidates: when relation type is unclear, create ambiguous_candidate with options
  6. Proper source/target assignment: process → has_parameter → pH 2.5 (not nickel → has_parameter → pH 2.5)
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from .config import GapCheckerSettings
from .repository import GapCheckerRepository
from .schemas import (
    CandidateFact,
    CandidateStatus,
    CandidateType,
    GapCheckRequest,
    GapCheckResult,
    GapCheckStatusData,
    MatchLevel,
    RelationOption,
)
from app.modules._shared.response import ModuleResponse, build_response


# Patterns for extracting numbers + units from text
PH_PATTERN = re.compile(r'pH\s*[:=]?\s*(\d+[.,]?\d*)', re.IGNORECASE)
TEMP_PATTERN = re.compile(r'(\d+[.,]?\d*)\s*°?\s*[Cc]', re.IGNORECASE)
CONC_PATTERN = re.compile(r'(\d+[.,]?\d*)\s*(g/l|g/L|мг/л|мг/л|kg/m|mol/L|моль/л)', re.IGNORECASE)
PRESSURE_PATTERN = re.compile(r'(\d+[.,]?\d*)\s*(MPa|МПа|atm|bar|кПа|kPa)', re.IGNORECASE)

# Process keywords for entity type hinting
PROCESS_KEYWORDS = {'leach', 'leaching', 'выщелач', 'flotation', 'флотаци', 'process', 'процесс',
                    'smelt', 'плавк', 'electroly', 'электрол'}
MATERIAL_KEYWORDS = {'nickel', 'никел', 'copper', 'мед', 'cobalt', 'кобальт', 'cu', 'ni', 'co',
                     'iron', 'желез', 'sulfur', 'сер', 'so2', 'so₂'}
PARAMETER_KEYWORDS = {'ph', 'temperature', 'температур', 'pressure', 'давлен', 'concentration',
                      'концентрац', 'voltage', 'напряж'}
EQUIPMENT_KEYWORDS = {'autoclave', 'автоклав', 'furnace', 'печь', 'reactor', 'реактор'}


class GapCheckerService:
    def __init__(
        self,
        repository: GapCheckerRepository,
        settings: GapCheckerSettings | None = None,
    ) -> None:
        self.repository = repository
        self.settings = settings or GapCheckerSettings()

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            module=self.settings.module_name,
            data={"module": self.settings.module_name, "healthy": True, "mode": "real"},
        )

    def status(self) -> ModuleResponse:
        count = self.repository.count()
        return build_response(
            status="ok",
            module=self.settings.module_name,
            data=GapCheckStatusData(
                mode="real",
                cache_dir=str(self.repository.cache_dir),
                candidates_count=count,
                high_threshold=self.settings.high_threshold,
                medium_threshold=self.settings.medium_threshold,
                weak_threshold=self.settings.weak_threshold,
                dependencies=["fastapi", "pydantic"],
            ).model_dump(mode="json"),
        )

    def mock(self) -> ModuleResponse:
        return build_response(
            status="mock",
            module=self.settings.module_name,
            data={"example": {"candidate_type": "relation", "status": "candidate"}},
        )

    def run(self, payload: GapCheckRequest) -> ModuleResponse:
        return self.check_gaps(payload)

    def check_gaps(self, payload: GapCheckRequest) -> ModuleResponse:
        result = self._check(payload)
        return build_response(
            status="real",
            module=self.settings.module_name,
            data=result.model_dump(mode="json"),
            confidence=result.top_score,
            debug={
                "gaps_detected": result.gaps_detected,
                "candidates_created": result.candidates_created,
                "duplicates_skipped": result.duplicates_skipped,
                "weak_matches_skipped": result.weak_matches_skipped,
                "ambiguous_created": result.ambiguous_created,
                "requires_expert_review": result.requires_expert_review,
                "top_score": result.top_score,
                "score_gap": result.score_gap,
            },
        )

    def _check(self, payload: GapCheckRequest) -> GapCheckResult:
        rag_results = payload.rag_results
        graph_nodes = payload.graph_nodes
        graph_edges = payload.graph_edges
        existing_candidates = payload.existing_candidates

        # Score calibration
        scores = [r.get("score", 0.0) for r in rag_results if isinstance(r.get("score"), (int, float))]
        top_score = max(scores) if scores else None
        score_gap = None
        if len(scores) >= 2:
            sorted_scores = sorted(scores, reverse=True)
            score_gap = sorted_scores[0] - sorted_scores[1]

        # Build graph index for multi-factor matching
        graph_node_labels = self._build_graph_node_index(graph_nodes)
        graph_edge_signatures = self._build_graph_edge_signatures(graph_edges)
        existing_candidate_signatures = self._build_candidate_signatures(existing_candidates)

        # Also load previously created candidates from repository
        prev_candidates = self.repository.list_candidates(document_id=payload.document_id)
        for pc in prev_candidates:
            if pc.relation_signature:
                existing_candidate_signatures.add(pc.relation_signature)

        candidates: list[CandidateFact] = []
        duplicates = 0
        weak_skipped = 0
        ambiguous_count = 0

        for rag in rag_results[:payload.limit]:
            score = rag.get("score", 0.0)
            rag_text = rag.get("text", "") or rag.get("matched_text", "") or ""
            title = rag.get("title", "") or ""
            slice_id = rag.get("slice_id")
            page = rag.get("page")

            # Match level
            if score >= self.settings.high_threshold:
                match_level = MatchLevel.high
            elif score >= self.settings.medium_threshold:
                match_level = MatchLevel.medium
            else:
                match_level = MatchLevel.weak

            if match_level == MatchLevel.weak and not self.settings.create_weak_candidates:
                weak_skipped += 1
                continue

            # Extract structured data from RAG text
            extracted = self._extract_structured_data(payload.query, rag_text, title)

            # Multi-factor matching against graph
            is_duplicate = self._is_duplicate_multi_factor(
                extracted, graph_node_labels, graph_edge_signatures, existing_candidate_signatures
            )

            if is_duplicate:
                duplicates += 1
                continue

            # GAP DETECTED — create candidate(s)
            new_candidates = self._create_candidates(
                payload, rag, score, rag_text, title, slice_id, page, match_level, extracted
            )

            for c in new_candidates:
                # Check dedup by signature
                if c.relation_signature and c.relation_signature in existing_candidate_signatures:
                    duplicates += 1
                    continue
                if c.relation_signature:
                    existing_candidate_signatures.add(c.relation_signature)

                candidates.append(c)
                if c.status == CandidateStatus.ambiguous_candidate:
                    ambiguous_count += 1

        # Save candidates
        if candidates:
            self.repository.save_candidates(candidates)

        candidates = candidates[:self.settings.max_candidates]

        return GapCheckResult(
            query=payload.query,
            document_id=payload.document_id,
            rag_results_count=len(rag_results),
            graph_nodes_count=len(graph_nodes),
            graph_edges_count=len(graph_edges),
            existing_candidates_count=len(existing_candidates),
            gaps_detected=len(candidates) > 0,
            candidates_created=len(candidates),
            candidates=candidates,
            duplicates_skipped=duplicates,
            weak_matches_skipped=weak_skipped,
            ambiguous_created=ambiguous_count,
            requires_expert_review=len(candidates) > 0,
            top_score=top_score,
            score_gap=score_gap,
            fallback_used=False,
        )

    def get_candidates(self, document_id: str | None = None) -> ModuleResponse:
        candidates = self.repository.list_candidates(document_id=document_id)
        return build_response(
            status="ok",
            module=self.settings.module_name,
            data={
                "count": len(candidates),
                "items": [c.model_dump(mode="json") for c in candidates],
            },
        )

    def export_to_pipeline(self, document_id: str, *, limit: int = 20) -> ModuleResponse:
        """Export candidates to downstream pipeline format (entities, relations, confidence, validation).

        Flow: rag_gap_checker → export → confidence → validation → expert_review → graph

        Rules:
          - status = candidate (never green/verified/human_approved)
          - source_module = rag_gap_checker
          - requires_review = True
          - Ambiguous candidates are NOT exported as final relations — they need disambiguation first.
          - Dedup: candidates already exported are marked with metadata.exported=True
        """
        all_candidates = self.repository.list_candidates(document_id=document_id)

        # Filter: skip already exported and ambiguous (need disambiguation)
        to_export: list[CandidateFact] = []
        skipped_ambiguous = 0
        skipped_exported = 0

        for c in all_candidates:
            if c.metadata.get("exported"):
                skipped_exported += 1
                continue
            if c.status == CandidateStatus.ambiguous_candidate:
                skipped_ambiguous += 1
                continue
            to_export.append(c)

        to_export = to_export[:limit]

        # Transform to downstream pipeline format
        exported_entities: list[dict[str, Any]] = []
        exported_relations: list[dict[str, Any]] = []
        exported_confidence_inputs: list[dict[str, Any]] = []
        exported_validation_inputs: list[dict[str, Any]] = []

        for c in to_export:
            if c.candidate_type == CandidateType.entity:
                entity = {
                    "entity_id": c.candidate_id,
                    "entity_type": c.entity_type or c.entity_type_hint or "unknown",
                    "status": "candidate",
                    "raw_text": c.raw_text or "",
                    "normalized_text": c.normalized_text or "",
                    "canonical_id": None,
                    "confidence": c.rag_score,
                    "confidence_reason": f"From rag_gap_checker, match_level={c.match_level.value}",
                    "extraction_method": "rag_gap_checker",
                    "source_document_id": c.source_document_id,
                    "slice_id": c.slice_id,
                    "page": c.page,
                    "text_span": c.evidence_text[:200] if c.evidence_text else None,
                    "source_module": "rag_gap_checker",
                    "requires_review": True,
                }
                exported_entities.append(entity)

                confidence_input = {
                    "item_type": "entity",
                    "item_id": c.candidate_id,
                    "entity_id": c.candidate_id,
                    "confidence": c.rag_score,
                    "confidence_level": c.match_level.value,
                    "confidence_reason": f"From rag_gap_checker, rag_score={c.rag_score:.3f}",
                    "status": "candidate",
                    "source_document_id": c.source_document_id,
                    "slice_id": c.slice_id,
                    "page": c.page,
                    "raw_text": c.raw_text,
                    "normalized_text": c.normalized_text,
                    "extraction_method": "rag_gap_checker",
                }
                exported_confidence_inputs.append(confidence_input)

                validation_input = {
                    "validation_id": f"val-{c.candidate_id}",
                    "item_type": "entity",
                    "item_id": c.candidate_id,
                    "validation_status": "needs_review",
                    "validation_reason": "Candidate from rag_gap_checker — requires expert review",
                    "required_review": True,
                    "source_document_id": c.source_document_id,
                    "slice_id": c.slice_id,
                    "page": c.page,
                    "confidence": c.rag_score,
                    "confidence_level": c.match_level.value,
                }
                exported_validation_inputs.append(validation_input)

            elif c.candidate_type == CandidateType.relation:
                relation = {
                    "relation_id": c.candidate_id,
                    "relation_type": c.relation_type or "described_in",
                    "status": "candidate",
                    "source_entity_id": f"entity:{c.source_entity_text}" if c.source_entity_text else None,
                    "target_entity_id": f"entity:{c.target_entity_text}" if c.target_entity_text else None,
                    "source_entity": {
                        "entity_id": f"entity:{c.source_entity_text}" if c.source_entity_text else None,
                        "entity_type": c.source_entity_type_hint or "unknown",
                        "raw_text": c.source_entity_text or "",
                        "normalized_text": (c.source_entity_text or "").lower().strip(),
                        "status": "candidate",
                        "confidence": c.rag_score,
                    },
                    "target_entity": {
                        "entity_id": f"entity:{c.target_entity_text}" if c.target_entity_text else None,
                        "entity_type": c.target_entity_type_hint or "unknown",
                        "raw_text": c.target_entity_text or "",
                        "normalized_text": (c.target_entity_text or "").lower().strip(),
                        "status": "candidate",
                        "confidence": c.rag_score,
                    },
                    "source_document_id": c.source_document_id,
                    "slice_id": c.slice_id,
                    "page": c.page,
                    "evidence_text": c.evidence_text or "",
                    "text_span": c.evidence_text[:200] if c.evidence_text else "",
                    "confidence": c.rag_score,
                    "confidence_reason": f"From rag_gap_checker, match_level={c.match_level.value}",
                    "extraction_method": "rag_gap_checker",
                    "source_module": "rag_gap_checker",
                    "requires_review": True,
                    # Structured parameter
                    "parameter_name": c.parameter_name,
                    "parameter_value": c.parameter_value,
                    "parameter_unit": c.parameter_unit,
                    "parameter_raw_value": c.parameter_raw_value,
                    "relation_signature": c.relation_signature,
                }
                exported_relations.append(relation)

                confidence_input = {
                    "item_type": "relation",
                    "item_id": c.candidate_id,
                    "relation_id": c.candidate_id,
                    "confidence": c.rag_score,
                    "confidence_level": c.match_level.value,
                    "confidence_reason": f"From rag_gap_checker, rag_score={c.rag_score:.3f}",
                    "status": "candidate",
                    "source_document_id": c.source_document_id,
                    "slice_id": c.slice_id,
                    "page": c.page,
                    "extraction_method": "rag_gap_checker",
                }
                exported_confidence_inputs.append(confidence_input)

                validation_input = {
                    "validation_id": f"val-{c.candidate_id}",
                    "item_type": "relation",
                    "item_id": c.candidate_id,
                    "validation_status": "needs_review",
                    "validation_reason": "Candidate from rag_gap_checker — requires expert review",
                    "required_review": True,
                    "source_document_id": c.source_document_id,
                    "slice_id": c.slice_id,
                    "page": c.page,
                    "confidence": c.rag_score,
                    "confidence_level": c.match_level.value,
                }
                exported_validation_inputs.append(validation_input)

        # Mark candidates as exported
        for c in to_export:
            c.metadata["exported"] = True
            c.metadata["exported_at"] = datetime.now(timezone.utc).isoformat()
        # Re-save (append with updated metadata — original stays for audit trail)
        if to_export:
            self.repository.save_candidates(to_export)

        return build_response(
            status="ok",
            module=self.settings.module_name,
            data={
                "document_id": document_id,
                "total_candidates": len(all_candidates),
                "exported": len(to_export),
                "skipped_ambiguous": skipped_ambiguous,
                "skipped_already_exported": skipped_exported,
                "entities": exported_entities,
                "relations": exported_relations,
                "confidence_inputs": exported_confidence_inputs,
                "validation_inputs": exported_validation_inputs,
                "next_steps": [
                    "Feed entities + relations into confidence module",
                    "Feed confidence results into validation module",
                    "Feed validation results into expert_review queue",
                    "Only expert_review approve (role=expert) → green → graph",
                ],
            },
        )

    # ===== Structured data extraction =====

    def _extract_structured_data(self, query: str, rag_text: str, title: str) -> dict[str, Any]:
        """Extract numbers, units, entity hints, and relation type from text."""
        combined = f"{title} {rag_text}".strip()
        query_lower = query.lower()
        text_lower = combined.lower()

        result: dict[str, Any] = {
            "query": query,
            "text": combined,
            "title": title,
            "process": None,
            "material": None,
            "parameter_name": None,
            "parameter_value": None,
            "parameter_unit": None,
            "parameter_raw_value": None,
            "relation_type": None,
            "entity_type_hints": [],
        }

        # Extract process
        result["process"] = self._find_process(text_lower, query_lower)

        # Extract material
        result["material"] = self._find_material(text_lower, query_lower)

        # Extract parameters (pH, temperature, concentration, pressure)
        param = self._extract_parameter(combined)
        if param:
            result["parameter_name"] = param["name"]
            result["parameter_value"] = param["value"]
            result["parameter_unit"] = param["unit"]
            result["parameter_raw_value"] = param["raw"]

        # Determine relation type
        result["relation_type"] = self._determine_relation_type(query_lower, text_lower, result)

        return result

    def _find_process(self, text: str, query: str) -> str | None:
        """Find process mention in text."""
        processes = {
            "heap leaching": ["heap leach", "кучное выщелач"],
            "leaching": ["leach", "выщелач"],
            "flotation": ["flotation", "флотаци"],
            "smelting": ["smelt", "плавк"],
            "electrowinning": ["electrowinning", "электрол"],
        }
        for proc_name, keywords in processes.items():
            for kw in keywords:
                if kw in text or kw in query:
                    return proc_name
        return None

    def _find_material(self, text: str, query: str) -> str | None:
        """Find material mention in text."""
        materials = {
            "nickel": ["nickel", "никел", "ni"],
            "copper": ["copper", "мед", "cu"],
            "cobalt": ["cobalt", "кобальт", "co"],
            "sulfur dioxide": ["so2", "so₂", "диоксид сер"],
        }
        for mat_name, keywords in materials.items():
            for kw in keywords:
                if kw in text or kw in query:
                    return mat_name
        return None

    def _extract_parameter(self, text: str) -> dict[str, Any] | None:
        """Extract parameter (name, value, unit) from text."""
        # pH
        m = PH_PATTERN.search(text)
        if m:
            val = float(m.group(1).replace(",", "."))
            return {"name": "pH", "value": val, "unit": None, "raw": m.group(0)}

        # Temperature
        m = TEMP_PATTERN.search(text)
        if m:
            val = float(m.group(1).replace(",", "."))
            return {"name": "temperature", "value": val, "unit": "°C", "raw": m.group(0)}

        # Concentration
        m = CONC_PATTERN.search(text)
        if m:
            val = float(m.group(1).replace(",", "."))
            return {"name": "concentration", "value": val, "unit": m.group(2), "raw": m.group(0)}

        # Pressure
        m = PRESSURE_PATTERN.search(text)
        if m:
            val = float(m.group(1).replace(",", "."))
            return {"name": "pressure", "value": val, "unit": m.group(2), "raw": m.group(0)}

        return None

    def _determine_relation_type(self, query: str, text: str, extracted: dict) -> str | None:
        """Determine relation type, prioritized by query intent."""
        q = query.lower()
        has_param = extracted.get("parameter_value") is not None
        has_material = extracted.get("material") is not None
        has_process = extracted.get("process") is not None

        # Query intent classification
        is_parameter_query = any(w in q for w in [
            "ph", "температур", "давлен", "концентрац", "извлеч", "recovery",
            "параметр", "parameter", "режим", "услов", "какой", "какая", "сколько"
        ])
        is_material_query = any(w in q for w in [
            "материал", "material", "what material", "какие материал"
        ])

        # Intent-based priority
        if is_parameter_query and has_param and has_process:
            param_name = extracted.get("parameter_name", "")
            if param_name in ("pH", "temperature", "pressure"):
                return "has_parameter"
            return "operates_at_condition"

        if is_material_query and has_material and has_process:
            return "uses_material"

        # Fallback: infer from data
        if has_param and has_process:
            param_name = extracted.get("parameter_name", "")
            if param_name in ("pH", "temperature", "pressure"):
                return "has_parameter"
            return "operates_at_condition"

        if has_material and has_process:
            return "uses_material"

        if has_param and not has_process:
            return "has_parameter"

        if any(w in q for w in ["связ", "relation", "connection", "описан"]):
            return "described_in"

        return None

    # ===== Multi-factor matching =====

    def _build_graph_node_index(self, graph_nodes: list[dict]) -> dict[str, list[str]]:
        """Build normalized label → list of node info for matching."""
        index: dict[str, list[str]] = {}
        for node in graph_nodes:
            label = (node.get("label") or node.get("raw_text") or node.get("normalized_text") or "").lower().strip()
            if not label:
                continue
            # Also add individual words
            words = label.split()
            for w in words:
                if len(w) > 2:
                    index.setdefault(w, []).append(label)
            index.setdefault(label, []).append(label)
        return index

    def _build_graph_edge_signatures(self, graph_edges: list[dict]) -> set[str]:
        """Build set of edge signatures for dedup."""
        sigs: set[str] = set()
        for edge in graph_edges:
            rtype = edge.get("relation_type") or edge.get("edge_type") or ""
            source = (edge.get("source_label") or edge.get("source_entity_text") or "").lower().strip()
            target = (edge.get("target_label") or edge.get("target_entity_text") or "").lower().strip()
            sig = f"{rtype}|{source}|{target}"
            sigs.add(sig)
        return sigs

    def _build_candidate_signatures(self, candidates: list[dict]) -> set[str]:
        """Build set of existing candidate signatures."""
        sigs: set[str] = set()
        for c in candidates:
            sig = c.get("relation_signature")
            if sig:
                sigs.add(sig)
        return sigs

    def _is_duplicate_multi_factor(
        self,
        extracted: dict,
        graph_node_index: dict[str, list[str]],
        graph_edge_signatures: set[str],
        existing_candidate_signatures: set[str],
    ) -> bool:
        """Multi-factor duplicate check: text overlap + edge signature + candidate signature."""
        # 1. Check relation signature against existing candidates
        sig = self._build_relation_signature(extracted)
        if sig and sig in existing_candidate_signatures:
            return True

        # 2. Check edge signature against graph
        rtype = extracted.get("relation_type")
        source = (extracted.get("process") or "").lower().strip()
        target = (extracted.get("material") or extracted.get("parameter_name") or "").lower().strip()
        if rtype and source and target:
            edge_sig = f"{rtype}|{source}|{target}"
            if edge_sig in graph_edge_signatures:
                return True

        # 3. Check if both source and target exist as graph nodes AND a relation exists
        if source and target:
            source_in_graph = any(source in k for k in graph_node_index.keys())
            target_in_graph = any(target in k for k in graph_node_index.keys())
            if source_in_graph and target_in_graph and rtype:
                # Both entities are in graph — check if relation exists
                edge_sig = f"{rtype}|{source}|{target}"
                if edge_sig in graph_edge_signatures:
                    return True

        return False

    def _build_relation_signature(self, extracted: dict) -> str | None:
        """Build dedup signature: relation_type|source|target|value|unit|doc_id."""
        rtype = extracted.get("relation_type")
        if not rtype:
            return None
        source = (extracted.get("process") or extracted.get("material") or "").lower().strip()
        target = (extracted.get("parameter_name") or extracted.get("material") or "").lower().strip()
        value = extracted.get("parameter_value")
        unit = extracted.get("parameter_unit") or ""
        doc_id = extracted.get("document_id", "")

        parts = [rtype, source, target]
        parts.append(str(value) if value is not None else "null")
        parts.append(str(unit) if unit else "null")
        parts.append(str(doc_id) if doc_id else "")
        return "|".join(parts)

    # ===== Candidate creation =====

    def _create_candidates(
        self,
        payload: GapCheckRequest,
        rag: dict,
        score: float,
        rag_text: str,
        title: str,
        slice_id: str | None,
        page: int | None,
        match_level: MatchLevel,
        extracted: dict,
    ) -> list[CandidateFact]:
        """Create candidate(s) from a RAG result with extracted data."""
        candidates: list[CandidateFact] = []
        rtype = extracted.get("relation_type")
        process = extracted.get("process")
        material = extracted.get("material")
        param_name = extracted.get("parameter_name")
        param_value = extracted.get("parameter_value")
        param_unit = extracted.get("parameter_unit")
        param_raw = extracted.get("parameter_raw_value")

        # Build relation signature
        extracted["document_id"] = payload.document_id
        sig = self._build_relation_signature(extracted)

        # Determine if ambiguous (multiple possible relation types)
        is_ambiguous = False
        options: list[RelationOption] = []

        if process and param_value and material:
            # Both has_parameter and uses_material are possible
            # Check if query intent resolves the ambiguity
            q = payload.query.lower()
            is_parameter_query = any(w in q for w in [
                "ph", "температур", "давлен", "концентрац", "извлеч", "recovery",
                "параметр", "parameter", "режим", "услов", "какой", "какая", "сколько"
            ])
            is_material_query = any(w in q for w in [
                "материал", "material", "what material", "какие материал"
            ])

            if is_parameter_query and not is_material_query:
                # Query intent resolves: create has_parameter candidate (not ambiguous)
                # But still record the alternative option
                candidate = CandidateFact(
                    candidate_type=CandidateType.relation,
                    status=CandidateStatus.candidate,
                    match_level=match_level,
                    rag_score=score,
                    rag_text=rag_text[:500],
                    evidence_text=rag_text[:500],
                    source_document_id=payload.document_id,
                    slice_id=slice_id,
                    page=page,
                    relation_type="has_parameter",
                    source_entity_text=process,
                    source_entity_type_hint="process",
                    target_entity_text=param_raw or f"{param_name} {param_value}",
                    target_entity_type_hint="parameter",
                    parameter_name=param_name,
                    parameter_value=param_value,
                    parameter_unit=param_unit,
                    parameter_raw_value=param_raw,
                    relation_signature=sig,
                    candidate_options=[
                        RelationOption(
                            relation_type="uses_material",
                            source_entity_text=process,
                            source_entity_type_hint="process",
                            target_entity_text=material,
                            target_entity_type_hint="material",
                        ),
                    ],
                    metadata={
                        "query": payload.query, "title": title,
                        "disambiguation_source": "query_intent",
                        "resolved_to": "has_parameter",
                    },
                )
                return [candidate]

            elif is_material_query and not is_parameter_query:
                # Query intent resolves: create uses_material candidate
                candidate = CandidateFact(
                    candidate_type=CandidateType.relation,
                    status=CandidateStatus.candidate,
                    match_level=match_level,
                    rag_score=score,
                    rag_text=rag_text[:500],
                    evidence_text=rag_text[:500],
                    source_document_id=payload.document_id,
                    slice_id=slice_id,
                    page=page,
                    relation_type="uses_material",
                    source_entity_text=process,
                    source_entity_type_hint="process",
                    target_entity_text=material,
                    target_entity_type_hint="material",
                    relation_signature=sig,
                    candidate_options=[
                        RelationOption(
                            relation_type="has_parameter",
                            source_entity_text=process,
                            source_entity_type_hint="process",
                            target_entity_text=param_raw or f"{param_name} {param_value}",
                            target_entity_type_hint="parameter",
                        ),
                    ],
                    metadata={
                        "query": payload.query, "title": title,
                        "disambiguation_source": "query_intent",
                        "resolved_to": "uses_material",
                    },
                )
                return [candidate]

            else:
                # Truly ambiguous — no clear intent
                is_ambiguous = True
                options = [
                    RelationOption(
                        relation_type="has_parameter",
                        source_entity_text=process,
                        source_entity_type_hint="process",
                        target_entity_text=param_raw or f"{param_name} {param_value}",
                        target_entity_type_hint="parameter",
                    ),
                    RelationOption(
                        relation_type="uses_material",
                        source_entity_text=process,
                        source_entity_type_hint="process",
                        target_entity_text=material,
                        target_entity_type_hint="material",
                    ),
                ]

        if is_ambiguous:
            # Create ambiguous candidate
            candidate = CandidateFact(
                candidate_type=CandidateType.relation,
                status=CandidateStatus.ambiguous_candidate,
                match_level=match_level,
                rag_score=score,
                rag_text=rag_text[:500],
                evidence_text=rag_text[:500],
                source_document_id=payload.document_id,
                slice_id=slice_id,
                page=page,
                relation_type=rtype,
                source_entity_text=process,
                source_entity_type_hint="process",
                target_entity_text=param_raw or material or title,
                target_entity_type_hint="parameter" if param_value else "material",
                parameter_name=param_name,
                parameter_value=param_value,
                parameter_unit=param_unit,
                parameter_raw_value=param_raw,
                relation_signature=sig,
                candidate_options=options,
                metadata={"query": payload.query, "title": title, "ambiguous": True},
            )
            candidates.append(candidate)
        elif rtype and (process or material or param_value):
            # Single clear candidate
            source_text = process or material or title
            source_hint = "process" if process else ("material" if material else None)
            target_text = param_raw or material or title
            target_hint = "parameter" if param_value else ("material" if material else None)

            candidate = CandidateFact(
                candidate_type=CandidateType.relation,
                status=CandidateStatus.candidate if match_level != MatchLevel.weak else CandidateStatus.weak_candidate,
                match_level=match_level,
                rag_score=score,
                rag_text=rag_text[:500],
                evidence_text=rag_text[:500],
                source_document_id=payload.document_id,
                slice_id=slice_id,
                page=page,
                relation_type=rtype,
                source_entity_text=source_text,
                source_entity_type_hint=source_hint,
                target_entity_text=target_text,
                target_entity_type_hint=target_hint,
                parameter_name=param_name,
                parameter_value=param_value,
                parameter_unit=param_unit,
                parameter_raw_value=param_raw,
                relation_signature=sig,
                metadata={"query": payload.query, "title": title},
            )
            candidates.append(candidate)
        else:
            # No clear relation — create entity candidate
            candidate = CandidateFact(
                candidate_type=CandidateType.entity,
                status=CandidateStatus.candidate if match_level != MatchLevel.weak else CandidateStatus.weak_candidate,
                match_level=match_level,
                rag_score=score,
                rag_text=rag_text[:500],
                evidence_text=rag_text[:500],
                source_document_id=payload.document_id,
                slice_id=slice_id,
                page=page,
                entity_type=self._guess_entity_type(rag_text, title),
                entity_type_hint=self._guess_entity_type(rag_text, title),
                raw_text=title or rag_text[:100],
                normalized_text=(title or rag_text[:100]).lower().strip(),
                relation_signature=sig,
                metadata={"query": payload.query, "title": title},
            )
            candidates.append(candidate)

        return candidates

    def _guess_entity_type(self, text: str, title: str) -> str | None:
        """Guess entity type from text."""
        combined = f"{title} {text}".lower()
        if any(w in combined for w in MATERIAL_KEYWORDS):
            return "Material"
        if any(w in combined for w in PROCESS_KEYWORDS):
            return "Process"
        if any(w in combined for w in PARAMETER_KEYWORDS):
            return "Parameter"
        if any(w in combined for w in EQUIPMENT_KEYWORDS):
            return "Equipment"
        return None
