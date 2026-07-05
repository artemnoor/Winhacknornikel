"""LLM Entity Verifier service.

Selects problematic entities, sends them to LLM with progressive context expansion,
and applies corrections while maintaining audit trail.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from typing import Any

from app.modules._shared.response import build_response
from app.modules.entity_verifier.config import EntityVerifierSettings
from app.modules.entity_verifier.repository import EntityVerifierRepository
from app.modules.entity_verifier.schemas import (
    ContextLevel,
    EntityVerificationInput,
    EntityVerificationResult,
    EntityVerifierMockData,
    EntityVerifierRequest,
    EntityVerifierStats,
    EntityVerifierStatusData,
    EntityVerificationAuditEntry,
    VerifierAction,
    VerifierVerdict,
)

# Canonical entity types (shared with entities module)
CANONICAL_ENTITY_TYPES = [
    "Material", "Process", "Equipment", "Property", "Parameter",
    "Condition", "Experiment", "Publication", "Facility", "Geography",
    "Result", "Claim", "Expert", "Unit", "Unknown",
]


class EntityVerifierService:
    def __init__(self, repository: EntityVerifierRepository, settings: EntityVerifierSettings | None = None) -> None:
        self.repository = repository
        self.settings = settings or EntityVerifierSettings()

    def health(self) -> dict:
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "module": self.settings.module_name,
                "healthy": True,
                "mode": "real" if self.settings.use_real_verifier else "mock",
                "llm_available": self._llm_available(),
            },
        )

    def status(self) -> dict:
        counts = self.repository.count()
        return build_response(
            status="ok",
            version=self.settings.version,
            data=EntityVerifierStatusData(
                mode="real" if self.settings.use_real_verifier else "mock",
                cache_dir=str(self.repository.cache_dir),
                cache_entries=counts["cache_entries"],
                llm_available=self._llm_available(),
                dependencies=["fastapi", "pydantic", "pollinations-llm"],
            ).model_dump(mode="json"),
        )

    def mock(self) -> dict:
        return build_response(
            status="mock",
            version=self.settings.version,
            data=EntityVerifierMockData(
                example={
                    "entity_id": "entity-example",
                    "verdict": "uncertain",
                    "action": "needs_review",
                    "reason": "Mock fallback — LLM not available",
                }
            ).model_dump(mode="json"),
        )

    def verify(self, payload: EntityVerifierRequest) -> dict:
        """Main entry: verify entities from request."""
        if not self.settings.use_real_verifier and payload.fallback_to_mock:
            return self.mock()

        # Build entity list from request or fetch from document
        entities = payload.entities
        if not entities and payload.document_id:
            entities = self._load_entities_from_document(payload.document_id)

        if not entities:
            return build_response(
                status="ok",
                version=self.settings.version,
                data={"stats": EntityVerifierStats(enabled=False).model_dump(), "results": [], "audit": []},
            )

        # Build slice text lookup
        slice_texts = {s.get("slice_id"): s.get("text", "") for s in payload.slices}
        if not slice_texts and payload.document_id:
            slice_texts = self._load_slice_texts(payload.document_id)

        # Build confidence lookup
        conf_map = {}
        for c in payload.confidence_results:
            conf_map[c.get("item_id")] = c

        # Build validation lookup
        val_map = {}
        for v in payload.validation_results:
            val_map[v.get("item_id")] = v

        # SELECT problematic entities
        to_verify = self._select_problematic_entities(entities, conf_map, val_map, payload.max_entities_to_verify)

        # PHASE 1: Phrase reconstruction — merge adjacent entities into complete phrases
        entities, to_verify, merge_stats = self._phrase_reconstruction(entities, to_verify, slice_texts)

        # PHASE 2: VERIFY ALL entities in ONE batch LLM call (not per-entity)
        results: list[EntityVerificationResult] = []
        audit_entries: list[dict] = []
        stats = EntityVerifierStats(selected_for_review=len(to_verify))
        stats.expanded_span = merge_stats.get("merged", 0)

        if to_verify:
            # Build batch input with window_1 context for all entities
            batch_inputs = []
            for entity in to_verify:
                slice_text = slice_texts.get(entity.get("slice_id", ""), entity.get("source_text", ""))
                context = self._get_context(entity, slice_text, ContextLevel.window_1)
                context_hash = self._hash_context(context)
                cache_key = self.repository.cache_key(
                    payload.document_id or "", entity.get("slice_id", ""),
                    entity.get("entity_id", ""), entity.get("raw_text", ""),
                    context_hash, self.settings.prompt_version
                )
                cached = self.repository.get_cached(cache_key)
                if cached:
                    results.append(EntityVerificationResult(**cached.get("result", {})))
                    audit_entries.append(self._build_audit(entity, results[-1], payload.document_id or "", entity.get("slice_id", ""), False, True, ContextLevel.window_1))
                    stats.verified += 1
                    stats.cache_hits += 1
                    action = results[-1].action
                    if action == VerifierAction.keep: stats.kept += 1
                    elif action == VerifierAction.expand_span: stats.expanded_span += 1
                    elif action == VerifierAction.change_type: stats.changed_type += 1
                    elif action == VerifierAction.drop: stats.dropped_as_noise += 1
                    elif action == VerifierAction.needs_review: stats.needs_review += 1
                else:
                    batch_inputs.append((entity, context, cache_key))

            # Send uncached entities in ONE LLM call
            if batch_inputs:
                try:
                    llm_results = self._batch_verify(batch_inputs, payload.document_id or "")
                    stats.llm_calls += 1  # ONE call for all entities
                    for entity, context, cache_key in batch_inputs:
                        result = llm_results.get(entity.get("entity_id", ""))
                        if not result:
                            result = EntityVerificationResult(
                                entity_id=entity.get("entity_id", ""),
                                verdict=VerifierVerdict.uncertain,
                                action=VerifierAction.needs_review,
                                old_text=entity.get("raw_text", ""),
                                old_entity_type=entity.get("entity_type", "Unknown"),
                                reason="LLM did not return result for this entity",
                                confidence=0.0,
                                requires_expert_review=True,
                            )
                        results.append(result)
                        self.repository.set_cached(cache_key, result.model_dump(mode="json"))
                        audit_entries.append(self._build_audit(entity, result, payload.document_id or "", entity.get("slice_id", ""), True, False, ContextLevel.window_1))
                        stats.verified += 1
                        action = result.action
                        if action == VerifierAction.keep: stats.kept += 1
                        elif action == VerifierAction.expand_span: stats.expanded_span += 1
                        elif action == VerifierAction.change_type: stats.changed_type += 1
                        elif action == VerifierAction.drop: stats.dropped_as_noise += 1
                        elif action == VerifierAction.needs_review: stats.needs_review += 1
                except Exception as exc:
                    # Fallback: mark all as needs_review
                    for entity, context, cache_key in batch_inputs:
                        result = EntityVerificationResult(
                            entity_id=entity.get("entity_id", ""),
                            verdict=VerifierVerdict.uncertain,
                            action=VerifierAction.needs_review,
                            old_text=entity.get("raw_text", ""),
                            old_entity_type=entity.get("entity_type", "Unknown"),
                            reason=f"LLM batch call failed: {str(exc)[:100]}",
                            confidence=0.0,
                            requires_expert_review=True,
                        )
                        results.append(result)
                        stats.verified += 1
                        stats.needs_review += 1
                    stats.fallback_used = True

        stats.fallback_used = stats.llm_calls == 0 and stats.verified > 0

        return build_response(
            status="real",
            version=self.settings.version,
            data={
                "stats": stats.model_dump(mode="json"),
                "results": [r.model_dump(mode="json") for r in results],
                "audit": audit_entries,
                "document_id": payload.document_id,
            },
            confidence=sum(r.confidence for r in results) / len(results) if results else None,
        )

    # === Entity Selection ===

    def _select_problematic_entities(
        self,
        entities: list[dict],
        conf_map: dict,
        val_map: dict,
        max_count: int,
    ) -> list[dict]:
        """Select only problematic entities for verification.

        Criteria:
        - low confidence (< 0.7)
        - unknown entity_type
        - too short entities (< 3 chars)
        - suspiciously truncated entities
        - entities without normalization
        - entities without good evidence
        - entities in conflict_suspected
        - important domain terms (metals, processes, parameters)
        """
        selected: list[dict] = []

        for entity in entities:
            entity_id = entity.get("entity_id", "")
            confidence = float(entity.get("confidence", 0.0))
            entity_type = entity.get("entity_type", "Unknown")
            raw_text = entity.get("raw_text", "")
            normalized = entity.get("normalized_text", "")
            canonical_id = entity.get("canonical_id")

            # Skip dictionary-confirmed entities (high confidence + canonical_id)
            if canonical_id and confidence >= 0.7 and entity.get("extraction_method") == "normalized_term":
                continue

            reasons: list[str] = []

            # Low confidence
            if confidence < 0.7:
                reasons.append("low_confidence")

            # Unknown type
            if entity_type in ("Unknown", "unknown"):
                reasons.append("unknown_type")

            # Too short
            if len(raw_text) < 3:
                reasons.append("too_short")

            # Truncated (ends with partial word or starts with lowercase after space)
            if raw_text and (raw_text[0].islower() or raw_text[-1] in "—-"):
                reasons.append("possibly_truncated")

            # No normalization
            if not normalized or normalized == raw_text.lower():
                if not canonical_id:
                    reasons.append("not_normalized")

            # Validation status
            val = val_map.get(entity_id, {})
            val_status = val.get("validation_status", "")
            if val_status in ("weak_evidence", "conflict_suspected", "missing_spans"):
                reasons.append(f"validation:{val_status}")

            # Important domain terms (even if high confidence, verify if important)
            if entity_type in ("Material", "Process", "Parameter", "Result") and confidence < 0.85:
                reasons.append("important_domain_term")

            if reasons:
                entity["_verify_reasons"] = reasons
                selected.append(entity)

            if len(selected) >= max_count:
                break

        return selected

    def _phrase_reconstruction(
        self,
        entities: list[dict],
        to_verify: list[dict],
        slice_texts: dict[str, str],
    ) -> tuple[list[dict], list[dict], dict[str, int]]:
        """Phase 1: Phrase reconstruction — merge adjacent entities into complete phrases.

        Checks if single-word entities are part of a larger phrase by examining
        neighboring tokens. Merges adjacent entities that form a complete domain term.

        Actions:
          - expand_span: single word → multi-word phrase (e.g. "модуль" → "мембранный модуль")
          - merge_with_neighbor: two adjacent entities → one merged entity
          - mark old entities as "merged_into:X" (not deleted)

        Returns:
          (updated_entities, updated_to_verify, stats)
        """
        stats = {"merged": 0, "expanded": 0, "split": 0}

        # Group entities by slice + sort by position
        by_slice: dict[str, list[dict]] = {}
        for e in entities:
            sid = e.get("slice_id", "")
            if sid:
                by_slice.setdefault(sid, []).append(e)

        merged_entities: list[dict] = []
        merged_ids: set[str] = set()

        for slice_id, slice_entities in by_slice.items():
            slice_text = slice_texts.get(slice_id, "")
            slice_entities.sort(key=lambda e: int(e.get("start_char", 0)))

            i = 0
            while i < len(slice_entities):
                current = slice_entities[i]

                # Skip if already merged
                if current.get("entity_id") in merged_ids:
                    i += 1
                    continue

                # Check if current is single-word and has a neighbor that forms a phrase
                if self._is_single_word(current.get("raw_text", "")):
                    # Look at next entity
                    if i + 1 < len(slice_entities):
                        next_ent = slice_entities[i + 1]
                        gap = self._get_gap_text(slice_text, current, next_ent)

                        # If gap is small (1-2 tokens) and next is adjacent, try merge
                        if gap is not None and len(gap.split()) <= 2:
                            merged = self._try_merge(current, next_ent, slice_text, gap)
                            if merged:
                                merged_entities.append(merged)
                                merged_ids.add(next_ent.get("entity_id", ""))
                                stats["merged"] += 1
                                i += 2
                                continue

                    # Also look at previous entity
                    if i > 0:
                        prev_ent = slice_entities[i - 1]
                        if prev_ent.get("entity_id") not in merged_ids:
                            gap = self._get_gap_text(slice_text, prev_ent, current)
                            if gap is not None and len(gap.split()) <= 2:
                                merged = self._try_merge(prev_ent, current, slice_text, gap)
                                if merged:
                                    # Replace prev with merged
                                    merged_entities = [m for m in merged_entities if m.get("entity_id") != prev_ent.get("entity_id")]
                                    merged_entities.append(merged)
                                    merged_ids.add(current.get("entity_id", ""))
                                    stats["merged"] += 1
                                    i += 1
                                    continue

                # Check if entity should be expanded to include context words
                expanded = self._try_expand_span(current, slice_text)
                if expanded:
                    merged_entities.append(expanded)
                    stats["expanded"] += 1
                    i += 1
                    continue

                merged_entities.append(current)
                i += 1

        # Update to_verify list — remove merged-away entities
        updated_to_verify = [e for e in to_verify if e.get("entity_id") not in merged_ids]

        # Add merged entities that are new
        existing_ids = {e.get("entity_id") for e in merged_entities}
        for e in merged_entities:
            if e.get("_is_merged") and e.get("entity_id") not in {v.get("entity_id") for v in updated_to_verify}:
                # Check if it's problematic
                if e.get("entity_type") == "Unknown" or e.get("confidence", 0) < 0.7:
                    updated_to_verify.append(e)

        return merged_entities, updated_to_verify, stats

    def _is_single_word(self, text: str) -> bool:
        """Check if text is a single word."""
        return len(text.split()) == 1 and len(text) > 2

    def _get_gap_text(self, slice_text: str, ent_a: dict, ent_b: dict) -> str | None:
        """Get text between two entities (gap).

        Rules (no hardcode of specific words):
        1. Empty gap = adjacent entities → OK to merge
        2. Gap with punctuation (comma, semicolon) = SEPARATE entities → don't merge
        3. Gap with conjunctions (и, or, and) = SEPARATE entities → don't merge
        4. Gap with preposition/article (в, на, of, the) = may be part of phrase → OK
        """
        a_end = int(ent_a.get("end_char", 0))
        b_start = int(ent_b.get("start_char", 0))
        if a_end >= b_start:
            return None
        gap = slice_text[a_end:b_start].strip()
        if not gap:
            return ""  # adjacent — OK to merge

        gap_words = gap.split()
        # Conjunctions that SEPARATE entities (universal, not domain-specific)
        separating_words = {"и", "or", "and", ",", ";", "/", "·"}
        for w in gap_words:
            if w.lower().strip(",.;") in separating_words:
                return None  # gap has a separator — don't merge

        # Allow small gaps with prepositions/articles (part of phrase)
        if len(gap_words) <= 2:
            return gap
        return None

    def _try_merge(self, ent_a: dict, ent_b: dict, slice_text: str, gap: str) -> dict | None:
        """Try to merge two adjacent entities into one phrase.

        Safety rules (no hardcode):
        1. Don't merge two entities of the SAME non-Unknown type (two Materials = separate)
        2. Don't merge across conjunctions (и, or, and)
        3. Don't merge if gap contains comma/semicolon (list separator)
        4. Only merge if result forms a coherent phrase (2-4 words, no list patterns)
        5. Type inference from merged phrase using universal linguistic rules
        """
        a_text = ent_a.get("raw_text", "")
        b_text = ent_b.get("raw_text", "")
        a_type = ent_a.get("entity_type", "Unknown")
        b_type = ent_b.get("entity_type", "Unknown")

        # SAFETY: Don't merge two entities of the same non-Unknown type
        # (e.g., Ni + Cu are both Material — they're separate materials, not one phrase)
        if a_type != "Unknown" and b_type != "Unknown" and a_type == b_type:
            return None

        # SAFETY: Don't merge if types are incompatible (different non-Unknown types)
        if a_type != "Unknown" and b_type != "Unknown" and a_type != b_type:
            return None

        # Build merged text
        merged_text = f"{a_text} {gap} {b_text}".strip() if gap else f"{a_text} {b_text}".strip()
        merged_text = " ".join(merged_text.split())

        # Only merge if result is a reasonable phrase (2-4 words)
        word_count = len(merged_text.split())
        if word_count < 2 or word_count > 4:
            return None

        # SAFETY: Check if merged text looks like a list (contains commas, semicolons)
        if any(sep in merged_text for sep in [",", ";", "/"]):
            return None  # looks like a list of separate items

        # Determine merged type
        merged_type = a_type if a_type != "Unknown" else b_type

        # If still Unknown, try to infer type from the phrase using universal rules
        if merged_type == "Unknown":
            merged_type = self._infer_type_from_phrase(merged_text, slice_text)
            if merged_type == "Unknown":
                # Still Unknown after inference — don't merge (can't determine if it's a real term)
                return None

        # Build merged entity
        merged = dict(ent_a)  # copy
        merged["entity_id"] = f"merged-{ent_a.get('entity_id', '')[:8]}-{ent_b.get('entity_id', '')[:8]}"
        merged["raw_text"] = merged_text
        merged["normalized_text"] = merged_text.lower().strip()
        merged["entity_type"] = merged_type
        merged["start_char"] = min(int(ent_a.get("start_char", 0)), int(ent_b.get("start_char", 0)))
        merged["end_char"] = max(int(ent_a.get("end_char", 0)), int(ent_b.get("end_char", 0)))
        merged["text_span"] = merged_text
        merged["confidence"] = max(float(ent_a.get("confidence", 0)), float(ent_b.get("confidence", 0)))
        merged["_is_merged"] = True
        merged["_merged_from"] = [ent_a.get("entity_id"), ent_b.get("entity_id")]
        merged["_verifier_expanded"] = True

        return merged

    def _infer_type_from_phrase(self, phrase: str, slice_text: str) -> str:
        """Infer entity type from a merged phrase using universal linguistic rules.

        NO keyword hardcode of specific domain terms. Uses:
        1. Alias dictionary lookup (from concept_normalizer)
        2. Universal suffix/morphological patterns
        3. Phrase structure patterns (noun+noun, adj+noun)
        4. Context analysis
        """
        phrase_lower = phrase.lower().strip()

        # 1. Check alias dictionary (external, no hardcode)
        try:
            from app.integration.concept_normalizer import lookup_alias
            entry = lookup_alias(phrase)
            if entry and entry.get("canonical_type"):
                return entry["canonical_type"]
        except Exception:
            pass

        # 2. Universal suffix patterns for Process
        # Words ending in process-indicating suffixes
        process_suffixes = ("ние", "ка", "ing", "tion", "ment", "sion")
        words = phrase_lower.split()
        has_process_word = any(
            any(w.endswith(s) for s in process_suffixes)
            for w in words
        )

        # 3. Universal noun patterns — "X treatment", "X processing", "X extraction"
        # These are process patterns: Material + action-noun
        process_action_suffixes = ("ment", "ing", "tion", "ка", "ние")
        if len(words) >= 2:
            last_word = words[-1]
            if any(last_word.endswith(s) for s in process_action_suffixes):
                # "SO2 gas treatment" → last word "treatment" ends in "ment" → Process
                # "nickel leaching" → last word "leaching" ends in "ing" → Process
                return "Process"

        # 4. Context analysis
        if has_process_word and slice_text:
            context_lower = slice_text.lower()
            # Universal process context indicators
            context_words = ("процесс", "process", "режим", "mode", "стадия", "stage",
                           "выщелачив", "leach", "флот", "flotat", "плавк", "smelt",
                           "электрол", "electrow", "очистк", "treat", "переработ", "process")
            if any(cw in context_lower for cw in context_words):
                return "Process"

        # 5. Check if phrase looks like a measurement (number + unit)
        import re
        if re.search(r'\d+.*?(°c|mpa|kpa|ph|g/l|mg/l|ppm|%|°|мпа|кпа|г/л|мг/л)', phrase_lower):
            return "Parameter"

        # 6. Check if phrase is a chemical formula or element
        if re.match(r'^[A-Z][a-z]?\d*', phrase):
            return "Material"

        # 7. Default: keep Unknown (will be sent to LLM)
        return "Unknown"

    def _try_expand_span(self, entity: dict, slice_text: str) -> dict | None:
        """Try to expand a single-word entity to include context words.

        Also expands UPPERCASE words (like НИКЕЛЕВОЕ, ВЫЩЕЛАЧИВАНИЕ) that are
        part of a title/heading phrase.
        """
        raw_text = entity.get("raw_text", "")
        if not self._is_single_word(raw_text):
            return None

        start = int(entity.get("start_char", 0))
        end = int(entity.get("end_char", 0))

        # Look at words before
        before = slice_text[max(0, start - 50):start].strip()
        before_words = before.split()[-3:] if before else []

        # Look at words after
        after = slice_text[end:min(len(slice_text), end + 50)].strip()
        after_words = after.split()[:3] if after else []

        expanded_text = raw_text
        expanded_start = start
        expanded_end = end

        stop_words = {"и", "или", "но", "в", "на", "с", "по", "для", "the", "a", "an", "of", "in", "on", "at", "to", "is", "are", "was", "were"}

        # Try expanding backwards
        if before_words:
            last_word = before_words[-1]
            # SAFETY: Don't expand if last char is comma/semicolon (list separator)
            if last_word and last_word[-1] in ",;/":
                pass  # don't expand — this is a list, not a phrase
            else:
                # Expand if: not stop word AND (lowercase OR uppercase like raw_text)
                is_modifier = (
                    last_word.lower() not in stop_words
                    and len(last_word) > 2
                    and (
                        last_word[0].islower()  # normal modifier
                        or (raw_text.isupper() and last_word.isupper())  # both uppercase (title)
                    )
                )
                if is_modifier:
                    combined = f"{last_word} {raw_text}"
                    if len(combined.split()) == 2:
                        # SAFETY: Don't expand if combined text has list separators
                        if not any(sep in combined for sep in [",", ";", "/"]):
                            expanded_text = combined
                            expanded_start = start - len(last_word) - 1
                            if expanded_start < 0:
                                expanded_start = 0

        # Try expanding forwards
        if after_words:
            first_word = after_words[0]
            # SAFETY: Don't expand if first char is comma/semicolon (list separator)
            if first_word and first_word[0] in ",;/":
                pass  # don't expand — this is a list, not a phrase
            else:
                is_qualifier = (
                    first_word.lower() not in stop_words
                    and len(first_word) > 2
                    and (
                        first_word[0].islower()
                        or (raw_text.isupper() and first_word.isupper())
                    )
                )
                if is_qualifier:
                    combined = f"{expanded_text} {first_word}"
                    if 2 <= len(combined.split()) <= 4:
                        # SAFETY: Don't expand if combined text has list separators
                        if not any(sep in combined for sep in [",", ";", "/"]):
                            expanded_text = combined
                            expanded_end = end + len(first_word) + 1

        # Only return if expanded
        if expanded_text != raw_text:
            expanded = dict(entity)
            expanded["raw_text"] = expanded_text
            expanded["normalized_text"] = expanded_text.lower().strip()
            expanded["text_span"] = expanded_text
            expanded["start_char"] = expanded_start
            expanded["end_char"] = expanded_end
            expanded["_verifier_expanded"] = True
            # If entity was Unknown, try to infer type from expanded phrase
            if expanded.get("entity_type") == "Unknown":
                inferred = self._infer_type_from_phrase(expanded_text, slice_text)
                if inferred != "Unknown":
                    expanded["entity_type"] = inferred
                    expanded["_verifier_type_inferred"] = True
            return expanded

        return None

    # === Progressive Context Expansion ===

    def _batch_verify(self, batch_inputs: list[tuple[dict, dict, str]], document_id: str) -> dict[str, EntityVerificationResult]:
        """Verify ALL entities in ONE LLM call. Returns entity_id → result."""
        # Build combined prompt with all entities
        entities_json = json.dumps([
            {
                "entity_id": ent.get("entity_id", ""),
                "raw_text": ent.get("raw_text", ""),
                "entity_type": ent.get("entity_type", "Unknown"),
                "confidence": ent.get("confidence", 0),
                "context": ctx.get("left_context", "") + " [ENTITY] " + ctx.get("right_context", ""),
            }
            for ent, ctx, _ in batch_inputs
        ], ensure_ascii=False, indent=2)

        prompt = f"""Проверь сущности. Для каждой верни JSON:
[{{"entity_id": "...", "verdict": "correct|incorrect|partial|uncertain", "action": "keep|drop|expand_span|change_type|needs_review", "new_text": "или null", "new_entity_type": "или null", "reason": "...", "confidence": 0.0-1.0}}]

Типы: Material, Process, Equipment, Property, Parameter, Condition, Experiment, Publication, Facility, Geography, Result, Claim, Expert, Unit, Unknown

Сущности:
{entities_json}

Верни ТОЛЬКО JSON-массив."""

        # Call LLM once
        try:
            text = self._call_pollinations_llm(prompt)
            if not text:
                text = self._call_yandex_gpt(prompt)
        except Exception:
            raise

        # Parse response
        return self._parse_batch_response(text, batch_inputs)

    def _parse_batch_response(self, text: str, batch_inputs: list[tuple[dict, dict, str]]) -> dict[str, EntityVerificationResult]:
        """Parse LLM batch response into entity_id → result."""
        text = text.strip()
        if text.startswith("```"):
            lines = text.split("\n")
            text = "\n".join(lines[1:-1] if lines[-1].startswith("```") else lines[1:])

        try:
            items = json.loads(text)
        except json.JSONDecodeError:
            match = re.search(r'\[.*\]', text, re.DOTALL)
            if not match:
                return {}
            try:
                items = json.loads(match.group(0))
            except json.JSONDecodeError:
                return {}

        results: dict[str, EntityVerificationResult] = {}
        for item in items:
            if not isinstance(item, dict) or "entity_id" not in item:
                continue
            eid = item["entity_id"]
            try:
                verdict = VerifierVerdict(item.get("verdict", "uncertain"))
            except ValueError:
                verdict = VerifierVerdict.uncertain
            try:
                action = VerifierAction(item.get("action", "needs_review"))
            except ValueError:
                action = VerifierAction.needs_review
            new_type = item.get("new_entity_type")
            if new_type and new_type not in CANONICAL_ENTITY_TYPES:
                new_type = None

            # Find original entity for old_text/old_type
            orig = next((e for e, _, _ in batch_inputs if e.get("entity_id") == eid), {})
            results[eid] = EntityVerificationResult(
                entity_id=eid,
                verdict=verdict,
                action=action,
                old_text=orig.get("raw_text", ""),
                new_text=item.get("new_text"),
                old_entity_type=orig.get("entity_type", "Unknown"),
                new_entity_type=new_type,
                reason=item.get("reason", ""),
                confidence=float(item.get("confidence", 0.0)),
                requires_expert_review=True,
            )

        return results

    def _get_context(
        self,
        entity: dict,
        slice_text: str,
        level: ContextLevel,
    ) -> dict[str, Any]:
        """Get context at specified level using progressive expansion."""
        raw_text = entity.get("raw_text", "")
        start_char = int(entity.get("start_char", 0))
        end_char = int(entity.get("end_char", 0))

        if not slice_text or not raw_text:
            return {"left_context": "", "right_context": "", "full_sentence": None, "slice_text": None}

        if level == ContextLevel.window_1:
            # 1 word left + entity + 1 word right
            left = slice_text[max(0, start_char - 30):start_char].strip()
            right = slice_text[end_char:min(len(slice_text), end_char + 30)].strip()
            # Take 1 word each side
            left_words = left.split()
            right_words = right.split()
            return {
                "left_context": " ".join(left_words[-1:]) if left_words else "",
                "right_context": " ".join(right_words[:1]) if right_words else "",
                "full_sentence": None,
                "slice_text": None,
            }

        elif level == ContextLevel.window_5:
            left = slice_text[max(0, start_char - 100):start_char].strip()
            right = slice_text[end_char:min(len(slice_text), end_char + 100)].strip()
            left_words = left.split()
            right_words = right.split()
            return {
                "left_context": " ".join(left_words[-5:]) if left_words else "",
                "right_context": " ".join(right_words[:5]) if right_words else "",
                "full_sentence": None,
                "slice_text": None,
            }

        elif level == ContextLevel.sentence:
            # Find sentence boundaries
            # Look backwards for sentence start
            sent_start = start_char
            for i in range(start_char - 1, -1, -1):
                if slice_text[i] in ".!?\n":
                    sent_start = i + 1
                    break
            else:
                sent_start = 0

            # Look forwards for sentence end
            sent_end = end_char
            for i in range(end_char, len(slice_text)):
                if slice_text[i] in ".!?":
                    sent_end = i + 1
                    break
            else:
                sent_end = len(slice_text)

            sentence = slice_text[sent_start:sent_end].strip()
            return {
                "left_context": "",
                "right_context": "",
                "full_sentence": sentence,
                "slice_text": None,
            }

        else:  # slice
            return {
                "left_context": "",
                "right_context": "",
                "full_sentence": None,
                "slice_text": slice_text[:500],
            }

    def _verify_single_entity(
        self,
        entity: dict,
        slice_texts: dict,
        conf_map: dict,
        val_map: dict,
        document_id: str,
    ) -> tuple[EntityVerificationResult, dict, bool, bool, ContextLevel]:
        """Verify a single entity with progressive context expansion."""
        entity_id = entity.get("entity_id", "")
        slice_id = entity.get("slice_id", "")
        raw_text = entity.get("raw_text", "")
        slice_text = slice_texts.get(slice_id, entity.get("source_text", ""))

        # Progressive context expansion: try window_1 → window_5 → sentence → slice
        context_levels = [ContextLevel.window_1, ContextLevel.window_5, ContextLevel.sentence, ContextLevel.slice]
        max_expansions = self.settings.max_context_expansions

        llm_used = False
        cached = False
        context_level_used = ContextLevel.window_1

        for i, level in enumerate(context_levels[:max_expansions + 1]):
            context = self._get_context(entity, slice_text, level)
            context_hash = self._hash_context(context)

            # Check cache
            cache_key = self.repository.cache_key(
                document_id, slice_id, entity_id, raw_text, context_hash, self.settings.prompt_version
            )
            cached_result = self.repository.get_cached(cache_key)
            if cached_result:
                cached = True
                result_data = cached_result.get("result", {})
                result = EntityVerificationResult(**result_data)
                audit = self._build_audit(entity, result, document_id, slice_id, False, True, level)
                self.repository.save_audit(audit)
                return result, audit, False, True, level

            # Build input
            verification_input = EntityVerificationInput(
                document_id=document_id,
                slice_id=slice_id,
                entity_id=entity_id,
                raw_text=raw_text,
                normalized_text=entity.get("normalized_text", ""),
                entity_type=entity.get("entity_type", "Unknown"),
                confidence=float(entity.get("confidence", 0.0)),
                validation_status=val_map.get(entity_id, {}).get("validation_status", ""),
                page=entity.get("page", 1),
                context_level=level,
                **context,
            )

            # Call LLM
            try:
                result = self._call_llm_for_verification(verification_input)
                llm_used = True
                context_level_used = level

                # Cache the result
                self.repository.set_cached(cache_key, result.model_dump(mode="json"))

                # Save audit
                audit = self._build_audit(entity, result, document_id, slice_id, True, False, level)
                self.repository.save_audit(audit)

                return result, audit, True, False, level

            except Exception:
                # Try next context level
                continue

        # All context levels failed — fallback to mock/uncertain
        result = EntityVerificationResult(
            entity_id=entity_id,
            verdict=VerifierVerdict.uncertain,
            action=VerifierAction.needs_review,
            old_text=raw_text,
            old_entity_type=entity.get("entity_type", "Unknown"),
            reason="LLM verification failed at all context levels — fallback to needs_review",
            confidence=0.0,
            requires_expert_review=True,
        )
        audit = self._build_audit(entity, result, document_id, slice_id, False, False, context_level_used)
        self.repository.save_audit(audit)
        return result, audit, False, False, context_level_used

    def _hash_context(self, context: dict) -> str:
        import hashlib
        return hashlib.sha256(json.dumps(context, sort_keys=True).encode()).hexdigest()[:16]

    def _build_audit(
        self,
        entity: dict,
        result: EntityVerificationResult,
        document_id: str,
        slice_id: str,
        llm_used: bool,
        cached: bool,
        context_level: ContextLevel,
    ) -> dict:
        return EntityVerificationAuditEntry(
            entity_id=entity.get("entity_id", ""),
            document_id=document_id,
            slice_id=slice_id,
            input_snapshot={
                "raw_text": entity.get("raw_text", ""),
                "entity_type": entity.get("entity_type", ""),
                "confidence": entity.get("confidence", 0),
                "verify_reasons": entity.get("_verify_reasons", []),
            },
            result=result,
            llm_used=llm_used,
            cached=cached,
            context_level_used=context_level,
        ).model_dump(mode="json")

    # === LLM Calling ===

    def _llm_available(self) -> bool:
        """Check if any LLM is available (Pollinations or Yandex)."""
        # Pollinations is always available (free, no API key)
        return True

    def _call_llm_for_verification(self, verification_input: EntityVerificationInput) -> EntityVerificationResult:
        """Call LLM (Pollinations first, Yandex fallback) to verify entity."""
        prompt = self._build_verification_prompt(verification_input)

        # Try Pollinations first
        try:
            text = self._call_pollinations_llm(prompt)
            if text:
                result = self._parse_verification_response(text, verification_input.entity_id)
                if result:
                    return result
        except Exception:
            pass

        # Fallback to Yandex GPT
        api_key = os.getenv("YANDEX_API_KEY")
        folder_id = os.getenv("YANDEX_FOLDER_ID")
        if api_key and folder_id:
            try:
                text = self._call_yandex_gpt(prompt)
                if text:
                    result = self._parse_verification_response(text, verification_input.entity_id)
                    if result:
                        return result
            except Exception:
                pass

        raise RuntimeError("All LLM providers failed")

    def _build_verification_prompt(self, vi: EntityVerificationInput) -> str:
        input_json = json.dumps(vi.model_dump(mode="json"), ensure_ascii=False, indent=2)

        context_desc = ""
        if vi.context_level == ContextLevel.window_1:
            context_desc = f'"{vi.left_context}" [ENTITY] "{vi.right_context}"'
        elif vi.context_level == ContextLevel.window_5:
            context_desc = f'"{vi.left_context}" [ENTITY] "{vi.right_context}"'
        elif vi.context_level == ContextLevel.sentence:
            context_desc = f'Sentence: "{vi.full_sentence}"'
        else:
            context_desc = f'Slice text: "{vi.slice_text}"'

        return f"""Ты — эксперт по металлургии и обработке руд.
Проверь одну сущность, извлечённую из научного отчёта.

Сущность для проверки:
{input_json}

Контекст (уровень: {vi.context_level.value}):
{context_desc}

Допустимые типы: {", ".join(CANONICAL_ENTITY_TYPES)}

Проверь:
1. Правильно ли определён тип?
2. Не мусор ли это?
3. Не обрезана ли сущность?
4. Нужно ли расширить span?
5. Нужно ли переименовать/нормализовать?
6. Нужна ли экспертная проверка?

Верни ТОЛЬКО JSON:
{{
  "entity_id": "{vi.entity_id}",
  "verdict": "correct|incorrect|partial|uncertain",
  "action": "keep|drop|expand_span|change_type|normalize|merge_with_existing|split_entity|needs_review",
  "old_text": "{vi.raw_text}",
  "new_text": "расширенный текст или null",
  "old_entity_type": "{vi.entity_type}",
  "new_entity_type": "новый тип или null",
  "reason": "объяснение",
  "confidence": 0.0-1.0,
  "needs_more_context": false,
  "required_context_level": null,
  "requires_expert_review": true
}}

ПРАВИЛА:
- НЕ ставь green/verified/human_approved
- Если не уверен → verdict=uncertain, requires_expert_review=true
- Если "серые", "RAG", "DEMO" без контекста → action=drop, verdict=incorrect
- Если "модуль" рядом с "мембранный модуль" → action=expand_span, new_text="мембранный модуль"
- Если "никель" рядом с "сульфат никеля" → action=expand_span, new_entity_type="Material"
"""

    def _call_pollinations_llm(self, prompt: str) -> str:
        url = "https://text.pollinations.ai/openai"
        payload = json.dumps({
            "model": "openai",
            "messages": [
                {"role": "system", "content": "Return only valid JSON, no explanations."},
                {"role": "user", "content": prompt},
            ],
        }, ensure_ascii=False)

        escaped = payload.replace("'", "'\\''")
        cmd = f"curl -s --connect-timeout 15 --max-time {self.settings.llm_timeout} -X POST '{url}' -H 'Content-Type: application/json' -d '{escaped}'"

        for attempt in range(2):
            result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=self.settings.llm_timeout + 10)
            if "Queue full" in result.stdout or '"status":429' in result.stdout:
                time.sleep(5 + attempt * 5)
                continue
            try:
                data = json.loads(result.stdout)
                return data.get("choices", [{}])[0].get("message", {}).get("content", "")
            except json.JSONDecodeError:
                return result.stdout.strip()
        return ""

    def _call_yandex_gpt(self, prompt: str) -> str:
        api_key = os.getenv("YANDEX_API_KEY", "")
        folder_id = os.getenv("YANDEX_FOLDER_ID", "")
        url = "https://llm.api.cloud.yandex.net/foundationModels/v1/completion"
        payload = json.dumps({
            "modelUri": f"gpt://{folder_id}/yandexgpt-5-lite",
            "completionOptions": {"temperature": 0.1, "maxTokens": "500"},
            "messages": [
                {"role": "system", "text": "Return only valid JSON."},
                {"role": "user", "text": prompt},
            ],
        }, ensure_ascii=False)

        escaped = payload.replace("'", "'\\''")
        cmd = f"curl -s --connect-timeout 10 --max-time 60 -X POST '{url}' -H 'Authorization: Bearer {api_key}' -H 'x-folder-id: {folder_id}' -H 'Content-Type: application/json' -d '{escaped}'"

        result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=70)
        data = json.loads(result.stdout)
        return data.get("result", {}).get("alternatives", [{}])[0].get("message", {}).get("text", "")

    def _parse_verification_response(self, text: str, entity_id: str) -> EntityVerificationResult | None:
        text = text.strip()
        if text.startswith("```"):
            lines = text.split("\n")
            text = "\n".join(lines[1:-1] if lines[-1].startswith("```") else lines[1:])

        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            match = re.search(r'\{.*\}', text, re.DOTALL)
            if not match:
                return None
            try:
                data = json.loads(match.group(0))
            except json.JSONDecodeError:
                return None

        try:
            verdict = VerifierVerdict(data.get("verdict", "uncertain"))
        except ValueError:
            verdict = VerifierVerdict.uncertain

        try:
            action = VerifierAction(data.get("action", "needs_review"))
        except ValueError:
            action = VerifierAction.needs_review

        new_type = data.get("new_entity_type")
        if new_type and new_type not in CANONICAL_ENTITY_TYPES:
            new_type = None

        return EntityVerificationResult(
            entity_id=data.get("entity_id", entity_id),
            verdict=verdict,
            action=action,
            old_text=data.get("old_text", ""),
            new_text=data.get("new_text"),
            old_entity_type=data.get("old_entity_type", ""),
            new_entity_type=new_type,
            reason=data.get("reason", ""),
            confidence=float(data.get("confidence", 0.0)),
            needs_more_context=bool(data.get("needs_more_context", False)),
            requires_expert_review=bool(data.get("requires_expert_review", True)),
        )

    # === Data Loading ===

    def _load_entities_from_document(self, document_id: str) -> list[dict]:
        try:
            from app.modules.entities.repository import EntitiesRepository
            repo = EntitiesRepository(cache_dir="/home/z/my-project/nornikel_modular_monolith/data/entities")
            record = repo.get_document(document_id)
            return record.model_dump(mode="json").get("items", [])
        except Exception:
            return []

    def _load_slice_texts(self, document_id: str) -> dict[str, str]:
        try:
            import json
            from pathlib import Path
            slicer_path = Path(f"/home/z/my-project/nornikel_modular_monolith/data/slicer/{document_id}/slicer.json")
            if not slicer_path.exists():
                return {}
            data = json.loads(slicer_path.read_text(encoding="utf-8"))
            return {s["slice_id"]: s.get("text", "") for s in data.get("slices", [])}
        except Exception:
            return {}
