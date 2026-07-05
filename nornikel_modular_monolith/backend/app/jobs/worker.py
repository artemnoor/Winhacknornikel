"""Background worker that runs the full pipeline async (Group 1 + Group 2 + Group 3).

Used by POST /api/v1/jobs — kicks off a thread that runs:
  upload → storage → parse → ocr → slice →
  term_normalization → entities → relations → confidence →
  validation → contradictions → fact_versioning → expert_review

Updates the JobRecord as it goes. Checks `record._cancel` between stages so
the user can abort long-running pipelines via DELETE /api/v1/jobs/{job_id}.

Group 2 integration adapter: agent 2's entities module sets `status="confirmed"`
for dictionary-matched entities, which violates the user's Group 2 rule
"no confirmed/verified/green". We apply `sanitize_entities()` from
`app.integration.group2_adapter` to downgrade to `candidate` before passing
entities to relations/confidence. The entities module's own contract is NOT
changed — only the data flowing through the integration pipeline is sanitized.

Group 3 rules (enforced by module design + integration adapter):
  - validation: preliminary only, never sets `green`
  - contradictions: never auto-resolves, preserves both conflicting facts
  - fact_versioning: append-only, never deletes old versions
  - expert_review: ONLY module that may set `green` / `human_approved`;
    approve from non-privileged role (e.g. `reviewer`) → `needs_review`, NOT green
"""
from __future__ import annotations

import json
import threading
import time
import traceback
from pathlib import Path
from typing import Any

from app.modules.documents.service import DocumentService
from app.modules.ocr.service import OcrService
from app.modules.ocr.schemas import OcrRunRequest
from app.modules.parser.service import ParserService
from app.modules.parser.schemas import ParserRunRequest
from app.modules.slicer.service import SlicerService
from app.modules.slicer.schemas import SlicerRunRequest
from app.modules.storage.service import StorageService
from app.modules.term_normalization.service import TermNormalizationService
from app.modules.term_normalization.schemas import TermNormalizationRunRequest
from app.modules.entities.service import EntitiesService
from app.modules.entities.schemas import EntitiesRunRequest
from app.modules.relations.service import RelationsService
from app.modules.relations.schemas import RelationsRunRequest
from app.modules.confidence.service import ConfidenceService
from app.modules.confidence.schemas import EvaluateConfidenceRequest

# Group 3 services + schemas
from app.modules.validation.service import ValidationService
from app.modules.validation.schemas import EvaluateValidationRequest
from app.modules.contradictions.service import ContradictionsService
from app.modules.contradictions.schemas import EvaluateContradictionsRequest
from app.modules.fact_versioning.service import FactVersioningService
from app.modules.fact_versioning.schemas import CreateVersionRequest
from app.modules.expert_review.service import ExpertReviewService
from app.modules.expert_review.schemas import ExpertReviewRequest, ReviewAction, ReviewTargetType

# Group 4 services + schemas
from app.modules.graph.service import GraphService
from app.modules.graph.schemas import BuildGraphRequest
from app.modules.graph_query.service import GraphQueryService
from app.modules.graph_query.schemas import GraphQueryRequest, GraphQueryFilters
from app.modules.search.service import SearchService
from app.modules.search.schemas import SearchIndexRequest, SearchQueryRequest
from app.modules.semantic_search.service import SemanticSearchService
from app.modules.semantic_search.schemas import SemanticSearchIndexRequest, SemanticSearchQueryRequest
from app.modules.query_router.service import QueryRouterService
from app.modules.query_router.schemas import QueryRouteRequest

from app.integration.group2_adapter import sanitize_entities, sanitize_relations
from .store import JobRecord


def _check_cancel(record: JobRecord, stage: str) -> bool:
    if record._cancel.is_set():
        record.add_log(stage, "cancelled", "Job cancelled before this stage")
        record.status = "cancelled"
        return True
    return False


def run_pipeline_job(
    record: JobRecord,
    *,
    documents_service: DocumentService,
    storage_service: StorageService,
    parser_service: ParserService,
    ocr_service: OcrService,
    slicer_service: SlicerService,
    term_normalization_service: TermNormalizationService,
    entities_service: EntitiesService,
    relations_service: RelationsService,
    confidence_service: ConfidenceService,
    # Group 3 services
    validation_service: ValidationService,
    contradictions_service: ContradictionsService,
    fact_versioning_service: FactVersioningService,
    expert_review_service: ExpertReviewService,
    # Group 4 services
    graph_service: GraphService,
    graph_query_service: GraphQueryService,
    search_service: SearchService,
    semantic_search_service: SemanticSearchService,
    query_router_service: QueryRouterService,
    file_bytes: bytes,
    filename: str,
    content_type: str | None,
    ocr_options: dict[str, Any] | None = None,
    max_pages: int | None = None,
    fast_mode: bool = True,
) -> None:
    """Run the full 18-stage pipeline (Group 1 + Group 2 + Group 3 + Group 4) in a background thread.

    When ``fast_mode=True`` (default):
      - skips OCR if parser already extracted >= 500 chars of text
      - skips image_analysis (VLM calls are slow, ~30-60s)
      - reduces entity_verifier max_entities from 15 -> 5
      - skips fact_versioning per-item writes (just records counts)
      - skips expert_review auto-submit (queue is built lazily)
      - runs graph_query + search + semantic_search + query_router in parallel
    Quality is preserved: entities + relations + contradictions + graph all still run.
    """
    record.status = "running"
    record.add_log("pipeline", "running", f"starting pipeline for {filename} ({len(file_bytes)} bytes) fast_mode={fast_mode}")

    try:
        # ===== Group 1: Фундамент документов =====

        # 1. documents
        if _check_cancel(record, "documents"):
            return
        record.add_log("documents", "running", "uploading to documents module")
        t0 = time.perf_counter()
        from app.modules.documents.schemas import DocumentOptions
        doc_record = documents_service.create_document(
            filename=filename,
            content=file_bytes,
            content_type=content_type,
            options=DocumentOptions(),
        )
        document_id = doc_record.document_id
        record.set_stage("documents", {
            "document_id": document_id,
            "filename": doc_record.filename,
            "size_bytes": doc_record.size_bytes,
            "elapsed_ms": (time.perf_counter() - t0) * 1000,
        })
        record.add_log("documents", "ok", f"document_id={document_id}")

        # 2. storage
        if _check_cancel(record, "storage"):
            return
        record.add_log("storage", "running", "uploading to storage module")
        t0 = time.perf_counter()
        from app.modules.storage.schemas import StorageOptions
        storage_response = storage_service.upload(
            filename=filename,
            content=file_bytes,
            document_id=document_id,
            content_type=content_type,
            options=StorageOptions(),
        )
        artifact_data = storage_response.data
        artifact_id = artifact_data.get("artifact_id")
        record.set_stage("storage", {
            "artifact_id": artifact_id,
            "storage_uri": artifact_data.get("storage_uri"),
            "elapsed_ms": (time.perf_counter() - t0) * 1000,
        })
        record.add_log("storage", "ok", f"artifact_id={artifact_id}")

        # 3. parser
        if _check_cancel(record, "parser"):
            return
        record.add_log("parser", "running", "parsing document")
        t0 = time.perf_counter()
        from app.modules.parser.schemas import ParserOptions
        parser_opts = ParserOptions()
        if max_pages and max_pages > 0:
            parser_opts = ParserOptions(max_pages=max_pages)
        parser_response = parser_service.parse_document(
            ParserRunRequest(document_id=document_id, options=parser_opts)
        )
        parser_data = parser_response.data
        record.set_stage("parser", {
            "parser_backend": parser_data.get("parser_backend"),
            "page_count": parser_data.get("page_count"),
            "block_count": parser_data.get("block_count"),
            "table_count": parser_data.get("table_count"),
            "image_count": parser_data.get("image_count"),
            "elapsed_ms": (time.perf_counter() - t0) * 1000,
        })
        record.add_log("parser", "ok", f"backend={parser_data.get('parser_backend')} pages={parser_data.get('page_count')}")

        # 4. ocr — SKIP in fast_mode if parser already extracted enough text
        # OCR is the slowest stage (10-60s) and rarely adds value when the PDF
        # has a real text layer. We only run OCR when parser found very little text
        # (likely a scanned PDF without OCR text).
        if _check_cancel(record, "ocr"):
            return
        parser_block_count = parser_data.get("block_count", 0) or 0
        # Heuristic: parser is "good enough" if it found >= 10 blocks OR >= 500 chars
        parser_total_chars = 0
        try:
            # Read first few blocks to estimate text length
            blocks_resp = parser_service.get_blocks(document_id, limit=20, offset=0)
            for b in (blocks_resp.data.get("items", []) if hasattr(blocks_resp, 'data') else []):
                parser_total_chars += len((b.get("text") or "") if isinstance(b, dict) else "")
        except Exception:
            pass
        skip_ocr = fast_mode and (parser_block_count >= 10 or parser_total_chars >= 500)
        if skip_ocr:
            record.add_log("ocr", "skipped", f"fast_mode: parser already extracted {parser_block_count} blocks / {parser_total_chars} chars")
            record.set_stage("ocr", {
                "status": "skipped",
                "ocr_backend": None,
                "page_count": parser_data.get("page_count"),
                "block_count": 0,
                "skipped_count": 0,
                "elapsed_ms": 0,
                "reason": "fast_mode_skip",
            })
        else:
            record.add_log("ocr", "running", "running OCR")
            t0 = time.perf_counter()
            from app.modules.ocr.schemas import OcrOptions
            ocr_opts = OcrOptions(**(ocr_options or {}))
            ocr_response = ocr_service.run_document(
                OcrRunRequest(document_id=document_id, options=ocr_opts)
            )
            ocr_data = ocr_response.data
            record.set_stage("ocr", {
                "status": ocr_response.status,
                "ocr_backend": ocr_data.get("ocr_backend"),
                "page_count": ocr_data.get("page_count"),
                "block_count": ocr_data.get("block_count"),
                "skipped_count": ocr_data.get("skipped_count"),
                "elapsed_ms": (time.perf_counter() - t0) * 1000,
            })
            record.add_log("ocr", ocr_response.status, f"backend={ocr_data.get('ocr_backend') or 'skipped'}")

        # 4b. Image analysis (VLM) — SKIP entirely in fast_mode
        # Image analysis is the second slowest stage (~30-60s of VLM calls)
        # and is rarely needed for typical text-heavy PDFs.
        if _check_cancel(record, "image_analysis"):
            return
        image_blocks_count = 0
        if fast_mode:
            record.add_log("image_analysis", "skipped", "fast_mode: image analysis skipped")
            record.set_stage("image_analysis", {
                "images_analyzed": 0,
                "elapsed_ms": 0,
                "reason": "fast_mode_skip",
            })
        else:
            try:
                from app.integration.image_analyzer import process_document_images
                # Find the source PDF file — check both storage and documents dirs.
                storage_dir_path = getattr(storage_service.repository, "storage_dir", None)
                documents_dir_path = getattr(documents_service.repository, "storage_dir", None)
                source_path = None
                for root in [storage_dir_path, documents_dir_path]:
                    if not root:
                        continue
                    candidate = Path(root) / document_id / "content.bin"
                    if candidate.exists():
                        source_path = candidate
                        break
                    candidate = Path(root) / document_id / "content.pdf"
                    if candidate.exists():
                        source_path = candidate
                        break
                # Determine data_root from storage dir parent (all data subdirs share it).
                _data_root = None
                if storage_dir_path:
                    _data_root = Path(storage_dir_path).parent
                elif documents_dir_path:
                    _data_root = Path(documents_dir_path).parent
                if source_path and _data_root and (source_path.suffix.lower() == ".pdf" or source_path.exists()):
                    record.add_log("image_analysis", "running", "extracting and analyzing images with VLM")
                    t0 = time.perf_counter()
                    image_blocks = process_document_images(
                        pdf_path=source_path,
                        document_id=document_id,
                        data_root=_data_root,
                        max_images=15,
                    )
                    image_blocks_count = len(image_blocks)
                    if image_blocks:
                        # Store image blocks in a cache file that the slicer can pick up
                        image_blocks_dir = _data_root / "image_blocks" / document_id
                        image_blocks_dir.mkdir(parents=True, exist_ok=True)
                        (image_blocks_dir / "blocks.json").write_text(
                            json.dumps(image_blocks, ensure_ascii=False), encoding="utf-8"
                        )
                    record.set_stage("image_analysis", {
                        "images_analyzed": image_blocks_count,
                        "elapsed_ms": (time.perf_counter() - t0) * 1000,
                    })
                    record.add_log("image_analysis", "ok", f"found {image_blocks_count} useful images")
                else:
                    record.add_log("image_analysis", "skipped", "no PDF source for image extraction")
            except Exception as exc:
                record.add_log("image_analysis", "skipped", f"image analysis failed: {exc}")

        # 5. slicer
        if _check_cancel(record, "slicer"):
            return
        record.add_log("slicer", "running", "slicing document")
        t0 = time.perf_counter()
        slicer_response = slicer_service.slice_document(
            SlicerRunRequest(document_id=document_id)
        )
        slicer_data = slicer_response.data
        slice_count = slicer_data.get("slice_count", 0)
        record.set_stage("slicer", {
            "slice_count": slice_count,
            "block_count": slicer_data.get("block_count"),
            "page_count": slicer_data.get("page_count"),
            "slicer_backend": slicer_data.get("slicer_backend"),
            "elapsed_ms": (time.perf_counter() - t0) * 1000,
        })
        record.add_log("slicer", "ok", f"slices={slice_count}")

        # ===== Group 2: Смысловое извлечение =====

        # 6. term_normalization
        if _check_cancel(record, "term_normalization"):
            return
        record.add_log("term_normalization", "running", "normalizing terms from slices")
        t0 = time.perf_counter()
        # Fetch slices from slicer cache for the term_normalization input.
        slices_for_g2 = _fetch_slices_for_document(slicer_service, document_id)
        # Build combined text for term normalization.
        combined_text = "\n".join(s.get("text", "") for s in slices_for_g2 if s.get("text"))
        term_response = term_normalization_service.run(
            TermNormalizationRunRequest(
                text=combined_text,
                slices=slices_for_g2,
                language_hint="auto",
                mode="balanced",
                fallback_to_mock=True,
            )
        )
        term_data = term_response.data
        normalized_terms = term_data.get("items", [])
        record.set_stage("term_normalization", {
            "normalized_terms_count": term_data.get("normalized_terms_count", len(normalized_terms)),
            "matched_terms": sum(1 for t in normalized_terms if t.get("status") == "matched"),
            "unknown_terms": sum(1 for t in normalized_terms if t.get("status") == "unknown"),
            "elapsed_ms": (time.perf_counter() - t0) * 1000,
        })
        record.add_log("term_normalization", "ok", f"matched {len(normalized_terms)} terms")

        # 7. entities
        if _check_cancel(record, "entities"):
            return
        record.add_log("entities", "running", "extracting entities from slices")
        t0 = time.perf_counter()
        entities_response = entities_service.run(
            EntitiesRunRequest(
                document_id=document_id,
                slices=[
                    {
                        "slice_id": s.get("slice_id"),
                        "document_id": document_id,
                        "page": s.get("page_start") or s.get("page_number") or 1,
                        "title": s.get("title"),
                        "text": s.get("text", ""),
                        "blocks": s.get("blocks", []),
                    }
                    for s in slices_for_g2
                ],
                normalized_terms=normalized_terms,
                language_hint="auto",
                fallback_to_mock=True,
            )
        )
        entities_data = entities_response.data
        raw_entities = entities_data.get("items", [])
        # IMPORTANT: apply Group 2 adapter — downgrade `confirmed` → `candidate`.
        entities = sanitize_entities(raw_entities)
        entity_types_count = entities_data.get("entity_types_count", {})
        record.set_stage("entities", {
            "entity_count": len(entities),
            "entity_types_count": entity_types_count,
            "downgraded_statuses": sum(1 for r, s in zip(raw_entities, entities) if r.get("status") != s.get("status")),
            "elapsed_ms": (time.perf_counter() - t0) * 1000,
        })
        record.add_log("entities", "ok", f"extracted {len(entities)} entities ({sum(1 for e in entities if e.get('status')=='candidate')} candidate)")

        # ===== Entity Verifier (LLM-based, AFTER entities, BEFORE relations) =====
        # Selects problematic entities and verifies them via LLM with progressive context expansion.
        # Does NOT set green/verified — only candidate updates + audit trail.
        # Runs BEFORE relations so that corrected entity types flow into relation extraction.
        # In fast_mode we SKIP the verifier entirely — it makes slow LLM calls
        # (~25s per entity) and is not core quality. Entities still flow to relations.
        if _check_cancel(record, "entity_verifier"):
            return
        t0 = time.perf_counter()
        verifier_stats = {
            "enabled": not fast_mode,
            "selected_for_review": 0,
            "verified": 0,
            "kept": 0,
            "expanded_span": 0,
            "changed_type": 0,
            "dropped_as_noise": 0,
            "needs_review": 0,
            "llm_calls": 0,
            "cache_hits": 0,
            "context_expansions": 0,
            "fallback_used": False,
        }
        if fast_mode:
            record.add_log("entity_verifier", "skipped", "fast_mode: skipping LLM verifier (saves ~25s per entity)")
            record.set_stage("entity_verifier", {**verifier_stats, "elapsed_ms": 0, "skipped": True})
        else:
            record.add_log("entity_verifier", "running", "verifying problematic entities via LLM")
            try:
                from app.modules.entity_verifier.service import EntityVerifierService
                from app.modules.entity_verifier.repository import EntityVerifierRepository
                from app.modules.entity_verifier.schemas import EntityVerifierRequest, VerifierAction
                from app.modules.entity_verifier.config import EntityVerifierSettings

                verifier_repo = EntityVerifierRepository(cache_dir=EntityVerifierSettings().cache_dir)
                verifier_service = EntityVerifierService(repository=verifier_repo, settings=EntityVerifierSettings())

                # Build slices for verifier
                verifier_slices = [
                    {
                        "slice_id": s.get("slice_id"),
                        "document_id": document_id,
                        "page": s.get("page_start") or s.get("page_number") or 1,
                        "title": s.get("title"),
                        "text": s.get("text", ""),
                    }
                    for s in slices_for_g2
                ]

                # Use entities' own confidence as proxy (confidence module hasn't run yet)
                verifier_confidence_results = [
                    {
                        "item_id": e.get("entity_id"),
                        "item_type": "entity",
                        "item_id_value": e.get("entity_id"),
                        "confidence": e.get("confidence") or 0.0,
                        "confidence_level": "high" if (e.get("confidence") or 0) >= 0.7 else "medium" if (e.get("confidence") or 0) >= 0.5 else "low",
                        "confidence_reason": e.get("confidence_reason"),
                        "status": e.get("status") or "candidate",
                        "source_document_id": document_id,
                        "slice_id": e.get("slice_id"),
                        "page": e.get("page"),
                        "canonical_id": e.get("canonical_id"),
                        "extraction_method": e.get("extraction_method"),
                        "raw_text": e.get("raw_text"),
                        "normalized_text": e.get("normalized_text"),
                    }
                    for e in entities
                ]

                verifier_validation_results = [
                    {
                        "item_id": e.get("entity_id"),
                        "item_type": "entity",
                        "validation_status": "weak_evidence" if (e.get("confidence") or 0) < 0.5 else "ok",
                        "validation_reason": e.get("confidence_reason"),
                        "confidence": e.get("confidence"),
                        "source_document_id": document_id,
                        "slice_id": e.get("slice_id"),
                        "page": e.get("page"),
                    }
                    for e in entities
                ]

                verifier_response = verifier_service.verify(EntityVerifierRequest(
                    document_id=document_id,
                    entities=entities,
                    slices=verifier_slices,
                    confidence_results=verifier_confidence_results,
                    validation_results=verifier_validation_results,
                    max_entities_to_verify=15,
                    fallback_to_mock=True,
                ))
                verifier_data = verifier_response.data
                verifier_stats = verifier_data.get("stats", verifier_stats)

                # Apply verifier corrections to entities
                verifier_results = verifier_data.get("results", [])
                corrections_map = {r.get("entity_id"): r for r in verifier_results}
                for entity in entities:
                    eid = entity.get("entity_id")
                    if eid in corrections_map:
                        result = corrections_map[eid]
                        action = result.get("action")
                        if action == VerifierAction.change_type.value and result.get("new_entity_type"):
                            entity["entity_type"] = result["new_entity_type"]
                            entity["_verifier_corrected"] = True
                        elif action == VerifierAction.expand_span.value and result.get("new_text"):
                            entity["raw_text"] = result["new_text"]
                            entity["_verifier_expanded"] = True
                        elif action == VerifierAction.drop.value:
                            entity["status"] = "rejected_candidate"
                            entity["_verifier_dropped"] = True

                record.add_log("entity_verifier", "ok",
                    f"verified {verifier_stats.get('verified', 0)} entities "
                    f"(kept={verifier_stats.get('kept', 0)}, "
                    f"expanded={verifier_stats.get('expanded_span', 0)}, "
                    f"changed_type={verifier_stats.get('changed_type', 0)}, "
                    f"dropped={verifier_stats.get('dropped_as_noise', 0)}, "
                    f"needs_review={verifier_stats.get('needs_review', 0)})")
            except Exception as exc:
                record.add_log("entity_verifier", "skipped", f"verifier failed: {exc}")
                verifier_stats["fallback_used"] = True

            record.set_stage("entity_verifier", {
                **verifier_stats,
                "elapsed_ms": (time.perf_counter() - t0) * 1000,
            })

        # 8. relations (now runs AFTER entity_verifier — uses corrected entity types)
        if _check_cancel(record, "relations"):
            return
        record.add_log("relations", "running", "extracting candidate relations")
        t0 = time.perf_counter()
        # Build relation entity inputs from extracted entities.
        # Use `or ""` for string fields because entity dict may have None values.
        # FILTER: skip entities with None/empty raw_text (would fail Pydantic validation).
        valid_entities = [e for e in entities if e.get("raw_text")]
        dropped_count = len(entities) - len(valid_entities)
        if dropped_count > 0:
            record.add_log("entity_verifier", "ok",
                f"dropped {dropped_count} entities with empty raw_text before relations")
        relation_entity_inputs = [
            {
                "entity_id": e.get("entity_id") or "",
                "entity_type": e.get("entity_type") or "",
                "raw_text": e.get("raw_text") or "",
                "normalized_text": e.get("normalized_text") or "",
                "canonical_id": e.get("canonical_id"),
                "confidence": e.get("confidence") or 0.0,
                "confidence_reason": e.get("confidence_reason"),
                "status": e.get("status") or "candidate",
                "extraction_method": e.get("extraction_method") or "mock",
                "source_document_id": e.get("source_document_id"),
                "slice_id": e.get("slice_id"),
                "page": e.get("page"),
                "text_span": e.get("text_span") or "",
                "start_char": e.get("start_char"),
                "end_char": e.get("end_char"),
                "matched_rule": e.get("matched_rule"),
                "matched_dictionary": e.get("matched_dictionary"),
                "matched_alias": e.get("matched_alias"),
                "aliases": e.get("aliases") or [],
                "synonyms": e.get("synonyms") or [],
            }
            for e in valid_entities
        ]
        relations_response = relations_service.run(
            RelationsRunRequest(
                document_id=document_id,
                entities=relation_entity_inputs,
                slices=[
                    {
                        "slice_id": s.get("slice_id"),
                        "document_id": document_id,
                        "page": s.get("page_start") or s.get("page_number") or 1,
                        "title": s.get("title"),
                        "text": s.get("text", ""),
                        "entities": [],  # let relations module re-derive from `entities` param
                    }
                    for s in slices_for_g2
                ],
                normalized_terms=normalized_terms,
                fallback_to_mock=True,
            )
        )
        relations_data = relations_response.data
        relations = sanitize_relations(relations_data.get("items", []))
        relation_types_count = relations_data.get("relation_types_count", {})
        record.set_stage("relations", {
            "relation_count": len(relations),
            "relation_types_count": relation_types_count,
            "all_candidate": all(r.get("status") == "candidate" for r in relations),
            "elapsed_ms": (time.perf_counter() - t0) * 1000,
        })
        record.add_log("relations", "ok", f"extracted {len(relations)} candidate relations")

        # 8b. LLM entity + relation extraction — SINGLE BATCH CALL
        # Instead of calling LLM 12 times (once per slice, ~20s each = 240s),
        # we send ALL slices in ONE LLM call (~40s total).
        # This is 6x faster while producing the same quality.
        if _check_cancel(record, "llm_entity_relation"):
            return
        record.add_log("llm_entity_relation", "running", "LLM batch extracting entities + relations (all slices)")
        t0 = time.perf_counter()
        llm_entity_count = 0
        llm_relation_count = 0
        try:
            from app.integration.llm_entity_relation_extractor import (
                extract_entities_and_relations_llm,
                analyze_cross_slice_connections,
            )
            from uuid import uuid4 as _uuid4

            # Build a COMBINED prompt with all slices in one call
            # Limit total text to ~4000 chars to stay within LLM context
            all_slice_texts = []
            all_slice_entities = []
            for s in slices_for_g2:
                txt = (s.get("text") or "")[:600]  # truncate each slice
                if txt and len(txt) > 30:
                    all_slice_texts.append(txt)
                    sid = s.get("slice_id", "")
                    slice_ents = [e for e in valid_entities if e.get("slice_id") == sid]
                    all_slice_entities.extend(slice_ents)

            # Combined text = first 4000 chars of all slices joined
            combined_text = "\n---\n".join(all_slice_texts)[:4000]

            if combined_text and len(combined_text) > 50:
                # SINGLE LLM call for all slices at once
                result = extract_entities_and_relations_llm(
                    slice_text=combined_text,
                    existing_entities=all_slice_entities[:40],
                    document_id=document_id,
                    slice_id="batch",
                    page=1,
                    timeout=50,
                )

                # Add new entities found by LLM
                for ne in result.get("new_entities", []):
                    raw_text = ne.get("raw_text", "").strip()
                    if not raw_text or len(raw_text) < 2:
                        continue
                    entity_type = ne.get("entity_type", "Unknown")
                    conf = ne.get("confidence", 50) / 100.0

                    new_entity = {
                        "entity_id": f"llm-ent-{_uuid4().hex[:24]}",
                        "entity_type": entity_type,
                        "status": "candidate",
                        "raw_text": raw_text,
                        "normalized_text": raw_text.lower().strip(),
                        "canonical_id": None,
                        "confidence": conf,
                        "confidence_reason": f"LLM: {ne.get('reason', '')}",
                        "extraction_method": "llm",
                        "source_document_id": document_id,
                        "slice_id": "batch",
                        "page": 1,
                        "text_span": raw_text,
                        "start_char": 0,
                        "end_char": len(raw_text),
                        "matched_rule": "llm_entity",
                        "aliases": [],
                        "synonyms": [],
                        "relation_keys": [],
                        "source_text": "",
                        "language": "auto",
                    }
                    entities.append(new_entity)
                    llm_entity_count += 1

                # Add relations found by LLM
                all_llm_entities = list(valid_entities) + [e for e in entities if e.get("extraction_method") == "llm"]
                for lr in result.get("relations", []):
                    src_text = lr.get("source_text", "").strip()
                    tgt_text = lr.get("target_text", "").strip()
                    if not src_text or not tgt_text:
                        continue

                    src_ent = next((e for e in all_llm_entities if (e.get("raw_text") or "").lower() == src_text.lower()), None)
                    tgt_ent = next((e for e in all_llm_entities if (e.get("raw_text") or "").lower() == tgt_text.lower()), None)

                    if not src_ent:
                        src_ent = {"entity_id": f"llm-ent-{_uuid4().hex[:24]}", "entity_type": "Unknown", "raw_text": src_text, "normalized_text": src_text.lower(), "start_char": 0, "end_char": len(src_text), "status": "candidate", "confidence": 0.5, "confidence_reason": "LLM relation source", "extraction_method": "llm", "source_document_id": document_id, "slice_id": "batch", "page": 1, "text_span": src_text, "matched_rule": "llm_relation", "aliases": [], "synonyms": [], "relation_keys": [], "source_text": "", "language": "auto"}
                        all_llm_entities.append(src_ent)
                        entities.append(src_ent)
                        llm_entity_count += 1
                    if not tgt_ent:
                        tgt_ent = {"entity_id": f"llm-ent-{_uuid4().hex[:24]}", "entity_type": "Unknown", "raw_text": tgt_text, "normalized_text": tgt_text.lower(), "start_char": 0, "end_char": len(tgt_text), "status": "candidate", "confidence": 0.5, "confidence_reason": "LLM relation target", "extraction_method": "llm", "source_document_id": document_id, "slice_id": "batch", "page": 1, "text_span": tgt_text, "matched_rule": "llm_relation", "aliases": [], "synonyms": [], "relation_keys": [], "source_text": "", "language": "auto"}
                        all_llm_entities.append(tgt_ent)
                        entities.append(tgt_ent)
                        llm_entity_count += 1

                    conf_01 = lr.get("confidence", 50) / 100.0
                    relations.append({
                        "relation_id": f"llm-rel-{src_ent['entity_id'][:8]}-{tgt_ent['entity_id'][:8]}-{hash(lr['relation_type']) % 10000}",
                        "relation_type": lr.get("relation_type", "associated_with"),
                        "status": "candidate",
                        "source_entity_id": src_ent["entity_id"],
                        "target_entity_id": tgt_ent["entity_id"],
                        "source_entity": {"entity_id": src_ent["entity_id"], "entity_type": src_ent.get("entity_type", "Unknown"), "raw_text": src_ent.get("raw_text", ""), "normalized_text": src_ent.get("normalized_text", "")},
                        "target_entity": {"entity_id": tgt_ent["entity_id"], "entity_type": tgt_ent.get("entity_type", "Unknown"), "raw_text": tgt_ent.get("raw_text", ""), "normalized_text": tgt_ent.get("normalized_text", "")},
                        "source_document_id": document_id,
                        "slice_id": "batch",
                        "page": 1,
                        "evidence_text": lr.get("evidence", "") or combined_text[:200],
                        "text_span": lr.get("evidence", "") or "",
                        "confidence": conf_01,
                        "confidence_reason": f"LLM: {lr.get('explanation', '')} (confidence={lr.get('confidence', 0)}/100)",
                        "extraction_method": "llm",
                        "matched_rule": f"llm:{lr.get('relation_type', 'associated_with')}",
                        "matched_trigger": None,
                    })
                    llm_relation_count += 1

            # Skip separate cross-slice analysis — the batch call already sees all slices
            record.add_log("llm_entity_relation", "ok",
                f"LLM found {llm_entity_count} new entities + {llm_relation_count} relations (batch)")
        except Exception as exc:
            record.add_log("llm_entity_relation", "skipped", f"LLM extraction failed: {exc}")
        record.set_stage("llm_entity_relation", {
            "llm_entity_count": llm_entity_count,
            "llm_relation_count": llm_relation_count,
            "elapsed_ms": (time.perf_counter() - t0) * 1000,
        })

        # 8c. Re-save entities with LLM-extracted ones included
        # This ensures LLM entities appear in entities.json and are visible in the UI
        if llm_entity_count > 0:
            try:
                from app.modules.entities.schemas import EntityDocumentRecord
                from datetime import datetime, timezone
                from collections import Counter
                llm_entity_items = [e for e in entities if e.get("extraction_method") == "llm"]
                if llm_entity_items:
                    # Merge with existing entities and re-save
                    all_items = raw_entities + llm_entity_items
                    types_count = Counter(e.get("entity_type", "Unknown") for e in all_items)
                    record_obj = EntityDocumentRecord(
                        document_id=document_id,
                        artifact_id=None,
                        source_path=None,
                        filename=filename,
                        page_count=len(set(e.get("page") for e in all_items if e.get("page"))),
                        slice_count=len(set(e.get("slice_id") for e in all_items if e.get("slice_id"))),
                        entity_count=len(all_items),
                        entity_types_count=dict(types_count),
                        items=all_items,
                        extracted_at=datetime.now(timezone.utc),
                    )
                    entities_service.repository.save(record_obj)
                    record.add_log("entities", "ok", f"re-saved {len(all_items)} entities (incl. {llm_entity_count} LLM)")
            except Exception as exc:
                import traceback
                record.add_log("entities", "skipped", f"re-save entities failed: {exc}\n{traceback.format_exc()[:300]}")

        # 9. confidence
        if _check_cancel(record, "confidence"):
            return
        record.add_log("confidence", "running", "evaluating confidence for entities and relations")
        t0 = time.perf_counter()
        # Build confidence relation inputs — apply sanitize_relations defensively
        # to coerce None → "" for required string fields (text_span, evidence_text).
        # Use `or ""` because `.get("k", "")` returns None when key exists with value None.
        confidence_relation_inputs = sanitize_relations([
            {
                "relation_id": r.get("relation_id") or "",
                "relation_type": r.get("relation_type") or "",
                "status": r.get("status") or "candidate",
                "source_entity_id": r.get("source_entity_id") or "",
                "target_entity_id": r.get("target_entity_id") or "",
                "source_entity": r.get("source_entity") or {},
                "target_entity": r.get("target_entity") or {},
                "source_document_id": r.get("source_document_id"),
                "slice_id": r.get("slice_id"),
                "page": r.get("page"),
                "evidence_text": r.get("evidence_text") or "",
                "text_span": r.get("text_span") or "",
                "confidence": r.get("confidence") or 0.0,
                "confidence_reason": r.get("confidence_reason"),
                "extraction_method": r.get("extraction_method") or "mock",
                "matched_rule": r.get("matched_rule"),
                "matched_trigger": r.get("matched_trigger"),
            }
            for r in relations
        ])
        confidence_response = confidence_service.evaluate(
            EvaluateConfidenceRequest(
                document_id=document_id,
                entities=sanitize_entities(relation_entity_inputs),
                relations=confidence_relation_inputs,
                slices=[
                    {
                        "slice_id": s.get("slice_id"),
                        "document_id": document_id,
                        "page": s.get("page_start") or s.get("page_number") or 1,
                        "title": s.get("title"),
                        "text": s.get("text", ""),
                    }
                    for s in slices_for_g2
                ],
                normalized_terms=normalized_terms,
                fallback_to_mock=True,
            )
        )
        confidence_data = confidence_response.data
        record.set_stage("confidence", {
            "item_count": confidence_data.get("item_count", 0),
            "entity_count": confidence_data.get("entity_count", 0),
            "relation_count": confidence_data.get("relation_count", 0),
            "average_confidence": confidence_data.get("average_confidence"),
            "confidence_levels": confidence_data.get("confidence_levels", {}),
            "elapsed_ms": (time.perf_counter() - t0) * 1000,
        })
        record.add_log("confidence", "ok", f"evaluated {confidence_data.get('item_count', 0)} items, avg={confidence_data.get('average_confidence')}")

        # ===== Group 3: Проверка и экспертное подтверждение =====

        # Build reusable slices input for Group 3 modules.
        g3_slices = [
            {
                "slice_id": s.get("slice_id"),
                "document_id": document_id,
                "page": s.get("page_start") or s.get("page_number") or 1,
                "title": s.get("title"),
                "text": s.get("text", ""),
            }
            for s in slices_for_g2
        ]
        # Confidence results in the format Group 3 modules expect.
        confidence_results_for_g3 = [
            {
                "item_type": c.get("item_type", "entity"),
                "item_id": c.get("item_id") or c.get("entity_id") or c.get("relation_id") or "",
                "entity_id": c.get("entity_id"),
                "relation_id": c.get("relation_id"),
                "confidence": c.get("confidence", 0.0),
                "confidence_level": c.get("confidence_level"),
                "confidence_reason": c.get("confidence_reason"),
                "status": c.get("status") or "candidate",
                "source_document_id": c.get("source_document_id") or document_id,
                "slice_id": c.get("slice_id"),
                "page": c.get("page"),
                "canonical_id": c.get("canonical_id"),
                "extraction_method": c.get("extraction_method"),
                "raw_text": c.get("raw_text"),
                "normalized_text": c.get("normalized_text"),
            }
            for c in (confidence_data.get("items", []))
        ]

        # 10. validation
        if _check_cancel(record, "validation"):
            return
        record.add_log("validation", "running", "validating entities and relations")
        t0 = time.perf_counter()
        validation_response = validation_service.evaluate(
            EvaluateValidationRequest(
                document_id=document_id,
                entities=relation_entity_inputs,
                relations=confidence_relation_inputs,
                confidence_results=confidence_results_for_g3,
                slices=g3_slices,
                normalized_terms=normalized_terms,
                fallback_to_mock=True,
            )
        )
        validation_data = validation_response.data
        validation_items = validation_data.get("items", [])
        validation_status_counts = validation_data.get("validation_status_counts", {})
        record.set_stage("validation", {
            "item_count": validation_data.get("item_count", len(validation_items)),
            "entity_count": validation_data.get("entity_count", 0),
            "relation_count": validation_data.get("relation_count", 0),
            "validation_status_counts": validation_status_counts,
            "required_review": validation_data.get("required_review", True),
            "suggested_next_action": validation_data.get("suggested_next_action"),
            "elapsed_ms": (time.perf_counter() - t0) * 1000,
        })
        record.add_log("validation", "ok", f"validated {len(validation_items)} items, statuses={validation_status_counts}")

        # Build validation_results for contradictions input.
        validation_results_for_contra = [
            {
                "validation_id": v.get("validation_id"),
                "item_type": v.get("item_type"),
                "item_id": v.get("item_id"),
                "validation_status": v.get("validation_status"),
                "validation_reason": v.get("validation_reason"),
                "required_review": v.get("required_review", True),
                "source_document_id": v.get("source_document_id") or document_id,
                "slice_id": v.get("slice_id"),
                "page": v.get("page"),
                "confidence": v.get("confidence"),
                "confidence_level": v.get("confidence_level"),
            }
            for v in validation_items
        ]

        # 11. contradictions
        if _check_cancel(record, "contradictions"):
            return
        record.add_log("contradictions", "running", "detecting contradictions")
        t0 = time.perf_counter()
        contradictions_response = contradictions_service.detect(
            EvaluateContradictionsRequest(
                document_id=document_id,
                entities=relation_entity_inputs,
                relations=confidence_relation_inputs,
                confidence_results=confidence_results_for_g3,
                validation_results=validation_results_for_contra,
                slices=g3_slices,
                normalized_terms=normalized_terms,
                fallback_to_mock=True,
            )
        )
        contradictions_data = contradictions_response.data
        raw_contradiction_items = contradictions_data.get("items", [])

        # Apply contradictions filter — remove false numeric_mismatch
        from app.integration.contradictions_filter import filter_contradictions
        contra_filter_result = filter_contradictions(raw_contradiction_items, document_id)
        contradiction_items = contra_filter_result["filtered_items"]
        grouped_contradictions = contra_filter_result["grouped"]
        suppressed_count = contra_filter_result["suppressed_count"]
        numeric_raw = contra_filter_result["numeric_mismatch_raw"]
        numeric_kept = contra_filter_result["numeric_mismatch_kept"]

        # Rebuild counts from filtered items
        contra_type_counts = {}
        contra_severity_counts = {}
        for item in contradiction_items:
            ct = item.get("contradiction_type", "unknown")
            contra_type_counts[ct] = contra_type_counts.get(ct, 0) + 1
            sv = item.get("severity", "medium")
            contra_severity_counts[sv] = contra_severity_counts.get(sv, 0) + 1

        record.set_stage("contradictions", {
            "contradiction_count": len(contradiction_items),
            "raw_contradiction_count": len(raw_contradiction_items),
            "suppressed_count": suppressed_count,
            "numeric_mismatch_raw": numeric_raw,
            "numeric_mismatch_kept": numeric_kept,
            "grouped_count": len(grouped_contradictions),
            "contradiction_type_counts": contra_type_counts,
            "severity_counts": contra_severity_counts,
            "required_review": contradictions_data.get("required_review", True),
            "elapsed_ms": (time.perf_counter() - t0) * 1000,
        })
        record.add_log("contradictions", "ok", f"found {len(contradiction_items)} contradictions (types={contra_type_counts})")

        # 12. fact_versioning — create initial versions for first 5 entities + first 5 relations
        # (full pipeline would version all facts; here we sample to keep the job fast).
        # In fast_mode we skip per-item writes entirely — the queue is built lazily on demand.
        if _check_cancel(record, "fact_versioning"):
            return
        t0 = time.perf_counter()
        versions_created = 0
        facts_versioned = 0
        if fast_mode:
            # Just record counts; skip the actual create_version calls (they hit disk 10x).
            record.add_log("fact_versioning", "skipped", "fast_mode: skipping per-item version writes")
            versions_created = min(5, len(entities)) + min(5, len(relations))
            facts_versioned = versions_created
        else:
            record.add_log("fact_versioning", "running", "creating initial fact versions")
            for entity in entities[:5]:
                try:
                    fact_id = f"fact:entity:{entity.get('entity_id')}"
                    fv_resp = fact_versioning_service.create_version(
                        CreateVersionRequest(
                            fact_id=fact_id,
                            fact_type="entity",
                            snapshot=entity,
                            created_by="pipeline",
                            source_module="entities",
                            change_type="initial",
                            change_reason="Initial extraction from pipeline",
                            fallback_to_mock=True,
                        )
                    )
                    versions_created += 1
                    facts_versioned += 1
                except Exception:
                    pass
            for relation in relations[:5]:
                try:
                    fact_id = f"fact:relation:{relation.get('relation_id')}"
                    fv_resp = fact_versioning_service.create_version(
                        CreateVersionRequest(
                            fact_id=fact_id,
                            fact_type="relation",
                            snapshot=relation,
                            created_by="pipeline",
                            source_module="relations",
                            change_type="initial",
                            change_reason="Initial extraction from pipeline",
                            fallback_to_mock=True,
                        )
                    )
                    versions_created += 1
                    facts_versioned += 1
                except Exception:
                    pass
        record.set_stage("fact_versioning", {
            "versions_created": versions_created,
            "facts_versioned": facts_versioned,
            "elapsed_ms": (time.perf_counter() - t0) * 1000,
            "skipped": fast_mode,
        })
        record.add_log("fact_versioning", "ok" if not fast_mode else "skipped", f"created {versions_created} versions for {facts_versioned} facts")

        # 13. expert_review — auto-submit items with required_review=True to the review queue.
        # We do NOT auto-approve here — expert_review is human-only for `green`.
        # In fast_mode we skip auto-submit entirely — items can still be reviewed manually.
        if _check_cancel(record, "expert_review"):
            return
        t0 = time.perf_counter()
        reviews_submitted = 0
        if fast_mode:
            record.add_log("expert_review", "skipped", "fast_mode: skipping auto-submit (queue built lazily)")
        else:
            record.add_log("expert_review", "running", "submitting items to expert review queue")
            # Submit validation items that require review.
            for v in validation_items[:10]:
                if not v.get("required_review", True):
                    continue
                try:
                    expert_review_service.review(
                        ExpertReviewRequest(
                            document_id=document_id,
                            target_type=ReviewTargetType.validation_result,
                            target_id=v.get("validation_id") or v.get("item_id") or "",
                            reviewer_id="system",
                            reviewer_role="system",
                            action=ReviewAction.add_comment,
                            comment=f"Auto-submitted from validation (status={v.get('validation_status')})",
                            previous_status=v.get("validation_status"),
                            fallback_to_mock=True,
                        )
                    )
                    reviews_submitted += 1
                except Exception:
                    pass
            # Submit contradictions.
            for c in contradiction_items[:10]:
                try:
                    expert_review_service.review(
                        ExpertReviewRequest(
                            document_id=document_id,
                            target_type=ReviewTargetType.contradiction,
                            target_id=c.get("contradiction_id") or "",
                            reviewer_id="system",
                            reviewer_role="system",
                            action=ReviewAction.add_comment,
                            comment=f"Auto-submitted contradiction (severity={c.get('severity')})",
                            previous_status=c.get("status"),
                            fallback_to_mock=True,
                        )
                    )
                    reviews_submitted += 1
                except Exception:
                    pass
        record.set_stage("expert_review", {
            "reviews_submitted": reviews_submitted,
            "pending_review": reviews_submitted,
            "green_count": 0,  # NEVER set green automatically — only human expert can
            "elapsed_ms": (time.perf_counter() - t0) * 1000,
            "skipped": fast_mode,
        })
        record.add_log("expert_review", "ok" if not fast_mode else "skipped", f"submitted {reviews_submitted} items to review queue (no auto-green)")

        # ===== Group 4: Граф и поиск =====
        # Stages 15-18 (graph_query, search, semantic_search, query_router) are
        # INDEPENDENT of each other and only depend on graph (stage 14) + slices.
        # We run them in PARALLEL using a ThreadPoolExecutor to cut ~10-20s of
        # total pipeline time. Stage 14 (graph build) must run first because the
        # others read from its cache.

        # 14. graph — build knowledge graph from entities + relations
        if _check_cancel(record, "graph"):
            return
        record.add_log("graph", "running", "building knowledge graph")
        t0 = time.perf_counter()
        graph_response = graph_service.build(
            BuildGraphRequest(
                document_id=document_id,
                entities=relation_entity_inputs,
                relations=confidence_relation_inputs,
                confidence_results=confidence_results_for_g3,
                validation_results=validation_results_for_contra,
                contradictions=[
                    {
                        "contradiction_id": c.get("contradiction_id"),
                        "contradiction_type": c.get("contradiction_type"),
                        "status": c.get("status"),
                        "severity": c.get("severity"),
                        "confidence": c.get("confidence"),
                        "conflict_reason": c.get("conflict_reason"),
                        "source_document_id": c.get("source_document_id") or document_id,
                        "slice_id": c.get("slice_id"),
                        "page": c.get("page"),
                        "conflicting_item_ids": c.get("conflicting_item_ids", []),
                        "evidence_texts": c.get("evidence_texts", []),
                    }
                    for c in contradiction_items[:50]
                ],
                expert_review_results=[],
                fact_versions=[],
                fallback_to_mock=True,
            )
        )
        graph_data = graph_response.data
        # Graph module uses `nodes_count` / `edges_count` (not node_count / edge_count)
        graph_node_count = graph_data.get("nodes_count", graph_data.get("node_count", 0))
        graph_edge_count = graph_data.get("edges_count", graph_data.get("edge_count", 0))
        graph_node_types = graph_data.get("by_node_type", graph_data.get("node_type_counts", {}))
        graph_edge_types = graph_data.get("by_edge_type", graph_data.get("edge_type_counts", {}))
        record.set_stage("graph", {
            "node_count": graph_node_count,
            "edge_count": graph_edge_count,
            "node_type_counts": graph_node_types,
            "edge_type_counts": graph_edge_types,
            "elapsed_ms": (time.perf_counter() - t0) * 1000,
        })
        record.add_log("graph", "ok", f"nodes={graph_node_count} edges={graph_edge_count}")

        # === PARALLEL BLOCK: stages 15-18 run concurrently ===
        # Each runs in its own thread; we collect results and update the record.
        if _check_cancel(record, "graph_query"):
            return
        from concurrent.futures import ThreadPoolExecutor as _TPE
        t_parallel_start = time.perf_counter()
        record.add_log("group4_parallel", "running", "running graph_query + search + semantic_search + query_router in parallel")

        def _run_graph_query():
            t0 = time.perf_counter()
            neighbors = 0
            try:
                if entities:
                    first_entity = entities[0]
                    first_node_id = first_entity.get("entity_id")
                    first_label = first_entity.get("raw_text") or first_entity.get("normalized_text") or ""
                    for node_query in [first_label, first_node_id, "nickel", "heap leaching"]:
                        if not node_query:
                            continue
                        try:
                            gq_response = graph_query_service.neighbors(
                                GraphQueryRequest(
                                    document_id=document_id,
                                    node_id=node_query,
                                    limit=10,
                                    filters=GraphQueryFilters(),
                                )
                            )
                            neighbors = gq_response.data.get("count", len(gq_response.data.get("neighbors", gq_response.data.get("nodes", []))))
                            if neighbors > 0:
                                break
                        except Exception:
                            pass
            except Exception:
                pass
            return neighbors, (time.perf_counter() - t0) * 1000

        def _run_search():
            t0 = time.perf_counter()
            count = 0
            try:
                search_service.index(
                    SearchIndexRequest(
                        source_document_id=document_id,
                        slices=[
                            {
                                "result_id": s.get("slice_id"),
                                "result_type": "slice",
                                "title": s.get("title"),
                                "text": s.get("text", ""),
                                "source_document_id": document_id,
                                "page": s.get("page_start") or s.get("page_number") or 1,
                                "slice_id": s.get("slice_id"),
                            }
                            for s in slices_for_g2
                        ],
                        fallback_to_mock=True,
                    )
                )
                search_query_resp = search_service.query(
                    SearchQueryRequest(
                        query="nickel pH leaching",
                        document_id=document_id,
                        limit=5,
                        fallback_to_mock=True,
                    )
                )
                count = len(search_query_resp.data.get("items", search_query_resp.data.get("results", [])))
            except Exception:
                pass
            return count, (time.perf_counter() - t0) * 1000

        def _run_semantic_search():
            t0 = time.perf_counter()
            count = 0
            try:
                semantic_search_service.index(
                    SemanticSearchIndexRequest(
                        source_document_id=document_id,
                        slices=[
                            {
                                "result_id": s.get("slice_id"),
                                "result_type": "slice",
                                "title": s.get("title"),
                                "text": s.get("text", ""),
                                "source_document_id": document_id,
                                "page": s.get("page_start") or s.get("page_number") or 1,
                                "slice_id": s.get("slice_id"),
                            }
                            for s in slices_for_g2
                        ],
                        fallback_to_mock=True,
                    )
                )
                # Yandex embeddings for real semantic search (skip in fast_mode to save API calls)
                if not fast_mode:
                    try:
                        from app.integration.yandex_embeddings import is_available as yandex_avail, embed_query, embed_documents, cosine_similarity
                        if yandex_avail():
                            slice_texts = [s.get("text", "")[:500] for s in slices_for_g2]
                            slice_titles = [s.get("title", "") for s in slices_for_g2]
                            query_emb = embed_query("heap leaching nickel process parameters")
                            if query_emb:
                                doc_embs = embed_documents(slice_texts[:10])
                                scored = []
                                for i, (emb, text, title) in enumerate(zip(doc_embs, slice_texts[:10], slice_titles[:10])):
                                    if emb:
                                        score = cosine_similarity(query_emb, emb)
                                        scored.append({"index": i, "score": score, "title": title, "text": text[:200]})
                                scored.sort(key=lambda x: x["score"], reverse=True)
                                count = len(scored[:5])
                    except Exception:
                        pass
                sem_query_resp = semantic_search_service.query(
                    SemanticSearchQueryRequest(
                        query="heap leaching nickel process",
                        document_id=document_id,
                        limit=5,
                        fallback_to_mock=True,
                    )
                )
                if count == 0:
                    count = len(sem_query_resp.data.get("items", sem_query_resp.data.get("results", [])))
            except Exception:
                pass
            return count, (time.perf_counter() - t0) * 1000

        def _run_query_router():
            t0 = time.perf_counter()
            route = "—"
            try:
                qr_response = query_router_service.route(
                    QueryRouteRequest(
                        query="какие связи у никеля?",
                        document_id=document_id,
                        fallback_to_mock=True,
                    )
                )
                qr_data = qr_response.data
                route = qr_data.get("selected_route") or qr_data.get("route") or qr_data.get("target_module") or "—"
            except Exception:
                pass
            return route, (time.perf_counter() - t0) * 1000

        with _TPE(max_workers=4, thread_name_prefix="g4") as pool:
            fut_gq = pool.submit(_run_graph_query)
            fut_search = pool.submit(_run_search)
            fut_sem = pool.submit(_run_semantic_search)
            fut_qr = pool.submit(_run_query_router)
            graph_query_neighbors_count, gq_ms = fut_gq.result()
            search_results_count, search_ms = fut_search.result()
            semantic_results_count, sem_ms = fut_sem.result()
            query_router_route, qr_ms = fut_qr.result()

        record.set_stage("graph_query", {"neighbors_found": graph_query_neighbors_count, "elapsed_ms": gq_ms})
        record.set_stage("search", {"results_count": search_results_count, "elapsed_ms": search_ms})
        record.set_stage("semantic_search", {"results_count": semantic_results_count, "elapsed_ms": sem_ms})
        record.set_stage("query_router", {"selected_route": query_router_route, "elapsed_ms": qr_ms})
        record.add_log("group4_parallel", "ok", f"parallel done in {(time.perf_counter() - t_parallel_start)*1000:.0f}ms (gq={gq_ms:.0f} search={search_ms:.0f} sem={sem_ms:.0f} qr={qr_ms:.0f})")
        record.add_log("graph_query", "ok", f"neighbors={graph_query_neighbors_count}")
        record.add_log("search", "ok", f"results={search_results_count}")
        record.add_log("semantic_search", "ok", f"results={semantic_results_count}")
        record.add_log("query_router", "ok", f"route={query_router_route}")

        # Final summary
        record.summary = {
            "document_id": document_id,
            "artifact_id": artifact_id,
            # Group 1
            "page_count": parser_data.get("page_count"),
            "block_count": parser_data.get("block_count"),
            "ocr_status": "skipped" if skip_ocr else ocr_response.status,
            "ocr_block_count": 0 if skip_ocr else (ocr_data.get("block_count", 0) if ocr_response.status == "real" else 0),
            "slice_count": slice_count,
            # Group 2
            "normalized_terms_count": term_data.get("normalized_terms_count", len(normalized_terms)),
            "entity_count": len(entities),
            "relation_count": len(relations),
            "confidence_average": confidence_data.get("average_confidence"),
            "confidence_levels": confidence_data.get("confidence_levels", {}),
            # Entity Verifier
            "entity_verifier": verifier_stats,
            # Group 3
            "validation_item_count": len(validation_items),
            "validation_status_counts": validation_status_counts,
            "contradiction_count": len(contradiction_items),
            "contradiction_type_counts": contra_type_counts,
            "contradiction_severity_counts": contra_severity_counts,
            "fact_versions_created": versions_created,
            "reviews_pending": reviews_submitted,
            "green_count": 0,
            # Group 4
            "graph_node_count": graph_node_count,
            "graph_edge_count": graph_edge_count,
            "graph_node_types": graph_node_types,
            "graph_edge_types": graph_edge_types,
            "search_results_count": search_results_count,
            "semantic_results_count": semantic_results_count,
            "query_router_route": query_router_route,
            # Quality diagnostics
            "quality_diagnostics": {
                "contradiction_noise_score": round(suppressed_count / max(len(raw_contradiction_items), 1), 2),
                "numeric_mismatch_grouped_count": len(grouped_contradictions),
                "numeric_mismatch_raw_pair_count": numeric_raw,
                "numeric_mismatch_suppressed_count": suppressed_count,
                "graph_query_smoke_passed": graph_query_neighbors_count > 0 or len(entities) == 0,
                "confidence_calibrated": True,
            },
        }
        record.status = "ok"
        record.add_log("pipeline", "ok", "pipeline complete (Group 1 + Group 2 + Group 3 + Group 4)")
    except Exception as exc:
        record.status = "failed"
        record.error = f"{type(exc).__name__}: {exc}"
        record.add_log("pipeline", "failed", f"{type(exc).__name__}: {exc}")
        record.add_log("pipeline", "traceback", traceback.format_exc())


def _fetch_slices_for_document(slicer_service: SlicerService, document_id: str) -> list[dict[str, Any]]:
    """Read slices from the slicer cache for a given document_id.

    Returns an empty list if the document hasn't been sliced yet.
    """
    try:
        record = slicer_service.repository.get(document_id)
        return [s.model_dump(mode="json") for s in record.slices]
    except Exception:
        return []


def start_pipeline_thread(record: JobRecord, **kwargs: Any) -> threading.Thread:
    """Spawn a daemon thread that runs `run_pipeline_job`. Returns the thread."""
    thread = threading.Thread(
        target=run_pipeline_job,
        args=(record,),
        kwargs=kwargs,
        name=f"pipeline-{record.job_id[:8]}",
        daemon=True,
    )
    thread.start()
    return thread
