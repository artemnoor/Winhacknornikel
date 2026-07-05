from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from .adapters import (
    ParsedSignal,
    clamp_score,
    confidence_level,
    extract_numeric_signature,
    is_opposite_claim,
    normalize_text,
    severity_from_confidence,
    unique,
)
from .config import ContradictionsSettings
from .repository import ContradictionDocumentNotFoundError, ContradictionsRepository, ContradictionNotFoundError, ContradictionSliceNotFoundError
from .response import ModuleResponse, build_response
from .schemas import (
    ContradictionConfidenceInput,
    ContradictionDocumentRecord,
    ContradictionDocumentSummary,
    ContradictionEntityInput,
    ContradictionItem,
    ContradictionRelationInput,
    ContradictionSeverity,
    ContradictionSliceInput,
    ContradictionStatus,
    ContradictionType,
    ContradictionsMockData,
    ContradictionsStatusData,
    EvaluateContradictionsRequest,
    NormalizedTermInput,
)


@dataclass(frozen=True)
class _SliceContext:
    document_id: str
    slice_id: str
    page: int
    text: str
    title: str | None


class ContradictionsService:
    def __init__(self, repository: ContradictionsRepository, settings: ContradictionsSettings | None = None) -> None:
        self.repository = repository
        self.settings = settings or ContradictionsSettings()

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "module": self.settings.module_name,
                "healthy": True,
                "mode": "real" if self.settings.use_real_contradictions else "mock",
                "strategy": "rule_based_conflict_detection",
            },
        )

    def status(self) -> ModuleResponse:
        summaries = self.repository.list_summaries()
        counts = self.repository.count()
        last_document = ContradictionDocumentSummary.model_validate(summaries[0]) if summaries else None
        return build_response(
            status="ok",
            version=self.settings.version,
            data=ContradictionsStatusData(
                mode="real" if self.settings.use_real_contradictions else "mock",
                cache_dir=str(self.settings.cache_dir),
                documents_count=counts["documents"],
                contradiction_count=counts["contradictions"],
                contradiction_type_counts=self._aggregate_counts(summaries, "contradiction_type_counts"),
                severity_counts=self._aggregate_counts(summaries, "severity_counts"),
                status_counts=self._aggregate_counts(summaries, "status_counts"),
                dependencies=[
                    "fastapi",
                    "pydantic",
                    "pytest",
                ],
                last_document=last_document,
            ).model_dump(mode="json"),
            debug={"repository": self.repository.__class__.__name__},
        )

    def mock(self) -> ModuleResponse:
        return build_response(
            status="mock",
            version=self.settings.version,
            data=ContradictionsMockData(
                example={
                    "document_id": "mock-document-id",
                    "items": [
                        {
                            "contradiction_id": "contra-mock-1",
                            "contradiction_type": "numeric_mismatch",
                            "status": "conflict_candidate",
                            "severity": "medium",
                        }
                    ],
                }
            ).model_dump(mode="json"),
            debug={"mode": "demo"},
        )

    def run(self, payload: EvaluateContradictionsRequest) -> ModuleResponse:
        return self.evaluate(payload)

    def evaluate(self, payload: EvaluateContradictionsRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = EvaluateContradictionsRequest(**kwargs)

        if not self.settings.use_real_contradictions and payload.fallback_to_mock:
            return self.mock()

        contexts = self._build_contexts(payload.document_id, payload.slices)
        signals = self._build_signals(payload, contexts)
        items = self._detect_contradictions(signals, contexts)

        # Apply fact_normalizer-based filter: only keep numeric_mismatch where both sides
        # have the SAME parameter_type AND same subject. Suppress false positives where
        # the module compared e.g. "temperature 80°C" vs "pH 2.5" just because both have numbers.
        items = self._filter_false_numeric_conflicts(items, payload.document_id)

        record = self._build_record(payload, items)
        self.repository.save(record)
        return self._build_response(record)

    def _filter_false_numeric_conflicts(
        self, items: list[ContradictionItem], document_id: str
    ) -> list[ContradictionItem]:
        """Filter out false-positive numeric_mismatch using fact_normalizer.

        Rules:
          - For numeric_mismatch: extract MeasurementFact from both evidence_texts.
            Keep only if both sides have:
              (a) at least 2 measurements extracted
              (b) same parameter_type (e.g. both "acidity" or both "temperature")
              (c) different values
              (d) same subject (process/material)
          - Deduplicate by contradiction_signature (subject + param + sorted values).
          - Other contradiction types are kept as-is.
        """
        try:
            from app.integration.fact_normalizer import (
                extract_measurement,
                find_subject,
                get_parameter_type,
                build_contradiction_signature,
                normalize_text,
            )
        except ImportError:
            # fact_normalizer not available — return as-is
            return items

        kept: list[ContradictionItem] = []
        seen_signatures: set[str] = set()

        for item in items:
            if item.contradiction_type.value != "numeric_mismatch":
                kept.append(item)
                continue

            evidence_texts = item.evidence_texts or []
            if len(evidence_texts) < 2:
                continue  # can't compare

            measurements = []
            for et in evidence_texts:
                if et:
                    m = extract_measurement(et)
                    if m:
                        measurements.append(m)

            if len(measurements) < 2:
                # Can't determine parameter type — suppress (safer)
                continue

            m_a = measurements[0]
            m_b = measurements[1]

            type_a = m_a.get("type") or get_parameter_type(m_a.get("name"))
            type_b = m_b.get("type") or get_parameter_type(m_b.get("name"))

            # Different parameter types (pH vs temperature) — NOT a conflict
            if not type_a or not type_b or type_a != type_b:
                continue

            # Same value — not a conflict
            val_a = m_a.get("value", 0)
            val_b = m_b.get("value", 0)
            if abs(val_a - val_b) < 0.001:
                continue

            # Find subject — must match on both sides
            subject_a = None
            subject_b = None
            for i, et in enumerate(evidence_texts):
                if et:
                    s = find_subject(et)
                    if s:
                        if i == 0 or subject_a is None:
                            subject_a = s
                        else:
                            subject_b = s
            # If we can't find subject on both sides, use the first found for both
            subject = subject_a or subject_b or "unknown"
            # Suppress if subjects clearly differ
            if subject_a and subject_b and subject_a != subject_b:
                continue

            # Build dedup signature
            sig = build_contradiction_signature(
                subject,
                m_a.get("name") or type_a,
                val_a,
                val_b,
                m_a.get("unit"),
                m_b.get("unit"),
                document_id,
            )
            if sig in seen_signatures:
                continue
            seen_signatures.add(sig)

            # Annotate the item with signature + parameter info
            try:
                item.contradiction_signature = sig
                item.parameter_name = m_a.get("name") or type_a
                item.parameter_type = type_a
                item.subject_text = subject
            except Exception:
                # If we can't annotate (frozen/extra attrs), still keep the item
                pass

            kept.append(item)

        return kept

    def detect(self, payload: EvaluateContradictionsRequest | None = None, **kwargs: Any) -> ModuleResponse:
        return self.evaluate(payload, **kwargs)

    def get_document(self, document_id: str) -> ModuleResponse:
        try:
            record = self.repository.get_document(document_id)
        except ContradictionDocumentNotFoundError as exc:
            raise KeyError(document_id) from exc
        return build_response(status="ok", version=self.settings.version, data=record.model_dump(mode="json"))

    def get_slice(self, slice_id: str) -> ModuleResponse:
        try:
            record = self.repository.get_slice(slice_id)
        except ContradictionSliceNotFoundError as exc:
            raise KeyError(slice_id) from exc
        return build_response(status="ok", version=self.settings.version, data=record.model_dump(mode="json"))

    def get_contradiction(self, contradiction_id: str) -> ModuleResponse:
        try:
            item = self.repository.get_contradiction(contradiction_id)
        except ContradictionNotFoundError as exc:
            raise KeyError(contradiction_id) from exc
        return build_response(status="ok", version=self.settings.version, data=item.model_dump(mode="json"))

    def _build_response(self, record: ContradictionDocumentRecord) -> ModuleResponse:
        return build_response(
            status="real",
            version=self.settings.version,
            data=record.model_dump(mode="json"),
            confidence=self._document_confidence(record),
            debug={
                "document_id": record.document_id,
                "contradiction_count": record.contradiction_count,
            },
        )

    def _build_contexts(self, document_id: str | None, slices: list[ContradictionSliceInput]) -> list[_SliceContext]:
        contexts: list[_SliceContext] = []
        for index, slice_item in enumerate(slices, start=1):
            contexts.append(
                _SliceContext(
                    document_id=slice_item.document_id or document_id or f"doc-{uuid4().hex[:8]}",
                    slice_id=slice_item.slice_id or f"slice-{index}",
                    page=slice_item.page or index,
                    text=slice_item.text,
                    title=slice_item.title,
                )
            )
        return contexts

    def _build_signals(self, payload: EvaluateContradictionsRequest, contexts: list[_SliceContext]) -> list[ParsedSignal]:
        validation_map = {item.item_id: item for item in payload.validation_results}
        signals: list[ParsedSignal] = []

        for entity in payload.entities:
            signals.append(
                ParsedSignal(
                    item_id=entity.entity_id,
                    item_type="entity",
                    entity_type=entity.entity_type,
                    relation_type=None,
                    canonical_id=entity.canonical_id,
                    normalized_text=entity.normalized_text,
                    raw_text=entity.raw_text,
                    evidence_text=entity.source_text or entity.text_span or entity.raw_text,
                    source_document_id=entity.source_document_id or payload.document_id,
                    slice_id=entity.slice_id,
                    page=entity.page,
                    confidence=entity.confidence,
                    confidence_reason=entity.confidence_reason,
                    extraction_method=entity.extraction_method,
                    status=entity.status,
                    source_item_ids=[],
                    target_item_ids=[],
                    validation_status=validation_map.get(entity.entity_id).validation_status if entity.entity_id in validation_map else None,
                )
            )

        for relation in payload.relations:
            signals.append(
                ParsedSignal(
                    item_id=relation.relation_id,
                    item_type="relation",
                    entity_type=None,
                    relation_type=relation.relation_type,
                    canonical_id=None,
                    normalized_text=normalize_text(relation.evidence_text or relation.text_span),
                    raw_text=relation.evidence_text or relation.text_span or "",
                    evidence_text=relation.evidence_text or relation.text_span or "",
                    source_document_id=relation.source_document_id or payload.document_id,
                    slice_id=relation.slice_id,
                    page=relation.page,
                    confidence=relation.confidence,
                    confidence_reason=relation.confidence_reason,
                    extraction_method=relation.extraction_method,
                    status=relation.status,
                    source_item_ids=[relation.source_entity_id],
                    target_item_ids=[relation.target_entity_id],
                    validation_status=validation_map.get(relation.relation_id).validation_status if relation.relation_id in validation_map else None,
                )
            )

        for confidence_result in payload.confidence_results:
            signals.append(
                ParsedSignal(
                    item_id=confidence_result.item_id,
                    item_type=confidence_result.item_type,
                    entity_type=None,
                    relation_type=None,
                    canonical_id=confidence_result.canonical_id,
                    normalized_text=confidence_result.normalized_text or "",
                    raw_text=confidence_result.raw_text or "",
                    evidence_text=confidence_result.raw_text or confidence_result.normalized_text or "",
                    source_document_id=confidence_result.source_document_id or payload.document_id,
                    slice_id=confidence_result.slice_id,
                    page=confidence_result.page,
                    confidence=confidence_result.confidence,
                    confidence_reason=confidence_result.confidence_reason,
                    extraction_method=confidence_result.extraction_method,
                    status=confidence_result.status,
                    source_item_ids=[],
                    target_item_ids=[],
                    validation_status=validation_map.get(confidence_result.item_id).validation_status if confidence_result.item_id in validation_map else None,
                )
            )

        for validation_result in payload.validation_results:
            signals.append(
                ParsedSignal(
                    item_id=validation_result.item_id,
                    item_type=validation_result.item_type,
                    entity_type=None,
                    relation_type=None,
                    canonical_id=None,
                    normalized_text="",
                    raw_text="",
                    evidence_text=validation_result.validation_reason or "",
                    source_document_id=validation_result.source_document_id or payload.document_id,
                    slice_id=validation_result.slice_id,
                    page=validation_result.page,
                    confidence=validation_result.confidence or 0.0,
                    confidence_reason=validation_result.validation_reason,
                    extraction_method="validation",
                    status=validation_result.validation_status,
                    source_item_ids=[],
                    target_item_ids=[],
                    validation_status=validation_result.validation_status,
                )
            )
        return signals

    def _detect_contradictions(self, signals: list[ParsedSignal], contexts: list[_SliceContext]) -> list[ContradictionItem]:
        candidates: list[ContradictionItem] = []
        seen_keys: set[tuple[Any, ...]] = set()
        grouped = self._group_signals(signals)

        for group_key, group in grouped.items():
            candidates.extend(self._detect_group_conflicts(group_key, group, seen_keys))

        return candidates

    def _group_signals(self, signals: list[ParsedSignal]) -> dict[str, list[ParsedSignal]]:
        grouped: dict[str, list[ParsedSignal]] = defaultdict(list)
        for signal in signals:
            key = self._signal_group_key(signal)
            grouped[key].append(signal)
        return grouped

    def _signal_group_key(self, signal: ParsedSignal) -> str:
        if signal.canonical_id:
            return f"canonical:{signal.canonical_id}"
        if signal.entity_type:
            return f"entity_type:{signal.entity_type.lower()}:{self._numeric_core(signal.evidence_text or signal.raw_text)}"
        if signal.relation_type:
            return f"relation:{signal.relation_type.lower()}:{self._numeric_core(signal.evidence_text or signal.raw_text)}"
        return f"text:{self._numeric_core(signal.evidence_text or signal.raw_text)}"

    def _numeric_core(self, text: str | None) -> str:
        signature = extract_numeric_signature(text)
        if not signature:
            return normalize_text(text or "")
        field = signature.get("field") or ""
        return field or normalize_text(text or "")

    def _detect_group_conflicts(
        self,
        group_key: str,
        group: list[ParsedSignal],
        seen_keys: set[tuple[Any, ...]],
    ) -> list[ContradictionItem]:
        """Detect REAL conflicts only.

        Old version emitted 4 kinds of candidates, two of which were pure noise:
          - _find_duplicates: any repeated text → "duplicate_conflict" (NOT a conflict, just duplication)
          - _find_source_disagreements: any text variation across slices → "source_disagreement" (NOT a conflict)

        New version keeps only:
          - numeric_mismatch: same subject + same parameter_type + DIFFERENT values (verified via fact_normalizer)
          - opposite_claim: explicit opposite language (Russian + English keywords)
          - effect_conflict (NEW): same subject + same condition (param+value+unit) → DIFFERENT outcome/effect text

        PERFORMANCE: groups can be huge (e.g. 356 entities with canonical_id
        wikidata:Q629 = iron, all grouped together → 63k pairs). We cap the
        group size at 30 signals (435 pairs max) to avoid O(n²) blowup.
        Quality is preserved because we keep the highest-confidence signals.
        """
        items: list[ContradictionItem] = []
        if len(group) < 2:
            return items

        # Cap group size to avoid O(n²) blowup.
        # With 30 signals → 435 pairs max (was unbounded, causing 63k+ pairs).
        # We keep the highest-confidence signals, which are most likely to
        # produce real conflicts.
        MAX_GROUP_SIZE = 30
        if len(group) > MAX_GROUP_SIZE:
            group = sorted(group, key=lambda s: s.confidence if s.confidence else 0.0, reverse=True)[:MAX_GROUP_SIZE]

        numeric_conflicts = self._find_numeric_conflicts(group)
        opposite_conflicts = self._find_opposite_conflicts(group)
        effect_conflicts = self._find_effect_conflicts(group)

        for conflict in numeric_conflicts + opposite_conflicts + effect_conflicts:
            key = conflict["dedupe_key"]
            if key in seen_keys:
                continue
            seen_keys.add(key)
            items.append(conflict["item"])
        return items

    def _find_numeric_conflicts(self, group: list[ParsedSignal]) -> list[dict[str, Any]]:
        """Find REAL numeric mismatches: same subject + same parameter_type + DIFFERENT values.

        Uses fact_normalizer.extract_measurement() to verify parameter type.
        Suppresses false positives where two signals have numbers but different
        parameter types (e.g. "pH 2.5" vs "temperature 80°C" → NOT a conflict).
        """
        items: list[dict[str, Any]] = []
        try:
            from app.integration.fact_normalizer import (
                extract_measurement,
                find_subject,
                get_parameter_type,
                normalize_text as fn_normalize,
            )
        except ImportError:
            # fact_normalizer unavailable — fall back to legacy signature matching
            return self._find_numeric_conflicts_legacy(group)

        # Extract (signal, measurement, subject) tuples — only signals with a real measurement
        enriched: list[tuple[ParsedSignal, dict[str, Any], str | None]] = []
        for signal in group:
            text = signal.evidence_text or signal.raw_text or signal.normalized_text
            if not text:
                continue
            m = extract_measurement(text)
            if not m:
                continue
            subject = find_subject(text) or "unknown"
            enriched.append((signal, m, subject))

        # Pairwise compare within group
        for i, (left, m_a, subj_a) in enumerate(enriched):
            for right, m_b, subj_b in enriched[i + 1 :]:
                if left.item_id == right.item_id:
                    continue

                # REQUIRE a real identified subject on both sides — "unknown" matches
                # produce too many false positives (random numbers from different contexts)
                if not subj_a or subj_a == "unknown" or not subj_b or subj_b == "unknown":
                    continue
                if subj_a != subj_b:
                    continue

                # Same parameter type required (e.g. both 'temperature')
                type_a = m_a.get("type") or get_parameter_type(m_a.get("name"))
                type_b = m_b.get("type") or get_parameter_type(m_b.get("name"))
                if not type_a or not type_b or type_a != type_b:
                    continue

                val_a = float(m_a.get("value", 0))
                val_b = float(m_b.get("value", 0))
                if abs(val_a - val_b) < 0.001:
                    continue  # Same value — not a conflict

                # Same parameter name OR same type with different names (e.g. temp vs temperature)
                unit_a = m_a.get("unit")
                unit_b = m_b.get("unit")
                different_unit = (unit_a or "") != (unit_b or "")

                if different_unit:
                    contradiction_type = ContradictionType.unit_mismatch
                else:
                    contradiction_type = ContradictionType.numeric_mismatch

                subject_label = subj_a if subj_a != "unknown" else subj_b or "unknown"
                param_name = m_a.get("name") or type_a
                confidence = 82 if contradiction_type == ContradictionType.numeric_mismatch else 76

                item = self._build_contradiction(
                    contradiction_type=contradiction_type,
                    signals=[left, right],
                    reason=(
                        f"{contradiction_type.value}: '{subject_label}' {param_name} "
                        f"= {val_a} {unit_a or ''} vs {val_b} {unit_b or ''}"
                    ).strip(),
                    confidence=confidence,
                    severity=severity_from_confidence(confidence),
                )
                # Annotate with fact-normalizer signature
                try:
                    item.contradiction_signature = (
                        f"numeric_mismatch|{fn_normalize(subject_label)}|{param_name}|"
                        f"{min(val_a, val_b)}|{unit_a or 'null'}|{max(val_a, val_b)}|{unit_b or 'null'}"
                    )
                    item.parameter_name = param_name
                    item.parameter_type = type_a
                    item.subject_text = subject_label
                except Exception:
                    pass
                items.append(item)
        return items

    def _find_numeric_conflicts_legacy(self, group: list[ParsedSignal]) -> list[dict[str, Any]]:
        """Legacy fallback when fact_normalizer is unavailable — kept for safety."""
        items: list[dict[str, Any]] = []
        signatures = []
        for signal in group:
            sig = extract_numeric_signature(signal.evidence_text or signal.raw_text or signal.normalized_text)
            if sig:
                signatures.append((signal, sig))
        for index, (left, left_sig) in enumerate(signatures):
            for right, right_sig in signatures[index + 1 :]:
                if left.item_id == right.item_id:
                    continue
                same_field = (left_sig.get("field") or "") == (right_sig.get("field") or "")
                different_value = (left_sig.get("value") or "") != (right_sig.get("value") or "")
                different_unit = (left_sig.get("unit") or "") != (right_sig.get("unit") or "")
                if same_field and (different_value or different_unit):
                    if different_unit and not different_value:
                        contradiction_type = ContradictionType.unit_mismatch
                    else:
                        contradiction_type = ContradictionType.numeric_mismatch
                    items.append(
                        self._build_contradiction(
                            contradiction_type=contradiction_type,
                            signals=[left, right],
                            reason=f"{contradiction_type.value} for '{left_sig.get('field') or 'value'}'",
                            confidence=82 if contradiction_type == ContradictionType.numeric_mismatch else 76,
                            severity=severity_from_confidence(82 if contradiction_type == ContradictionType.numeric_mismatch else 76),
                        )
                    )
        return items

    def _find_opposite_conflicts(self, group: list[ParsedSignal]) -> list[dict[str, Any]]:
        """Find opposite-claim conflicts: same subject + explicit opposite language.

        Without subject filtering, words like "выше/ниже" (above/below) or
        "больше/меньше" (more/less) match across completely unrelated texts and
        produce hundreds of false positives. We now require:
          - Both signals share the same subject (process/material via find_subject)
          - OR both signals have the same canonical_id (already same entity)
        """
        items: list[dict[str, Any]] = []
        try:
            from app.integration.fact_normalizer import find_subject
        except ImportError:
            find_subject = None  # type: ignore

        # Pre-compute subject for each signal
        subjects: list[str | None] = []
        for signal in group:
            text = signal.evidence_text or signal.raw_text
            subj = find_subject(text) if find_subject else None
            subjects.append(subj)

        for index, left in enumerate(group):
            for right_idx, right in enumerate(group[index + 1 :], start=index + 1):
                if left.item_id == right.item_id:
                    continue

                subj_a = subjects[index]
                subj_b = subjects[right_idx]

                # Require same subject (or same canonical_id) — prevents random
                # cross-context opposite-keyword matches
                same_subject = (
                    (subj_a and subj_b and subj_a == subj_b)
                    or (left.canonical_id and right.canonical_id and left.canonical_id == right.canonical_id)
                )
                if not same_subject:
                    continue

                if is_opposite_claim(left.evidence_text or left.raw_text, right.evidence_text or right.raw_text):
                    items.append(
                        self._build_contradiction(
                            contradiction_type=ContradictionType.opposite_claim,
                            signals=[left, right],
                            reason=f"opposite claim: '{subj_a or subj_b or 'same entity'}' described with conflicting language",
                            confidence=78,
                            severity=severity_from_confidence(78),
                        )
                    )
        return items

    def _find_effect_conflicts(self, group: list[ParsedSignal]) -> list[dict[str, Any]]:
        """Find effect conflicts: same subject + same condition → DIFFERENT outcome/effect.

        Real conflict example:
          Signal A: "Нагрев до 200°C → образование оксида" (heating to 200°C → oxide forms)
          Signal B: "Нагрев до 200°C → растворение"        (heating to 200°C → dissolves)

        Both signals describe the SAME subject + SAME condition (200°C) but DIFFERENT effects.
        This is the canonical conflict type the user requested.

        Algorithm:
          1. For every signal with a measurable condition (parameter+value via fact_normalizer),
             compute a "condition_key" = (subject, parameter_type, value, unit).
          2. Group signals by condition_key.
          3. For each group with 2+ signals, compare the "effect_text" — the part of evidence
             that is NOT the condition itself.
          4. If two signals in the same group have DIFFERENT effect_text (after normalization),
             emit an effect_conflict.
        """
        items: list[dict[str, Any]] = []
        try:
            from app.integration.fact_normalizer import (
                extract_measurement,
                find_subject,
                normalize_text as fn_normalize,
            )
        except ImportError:
            return items

        # Build (signal, subject, measurement, effect_text) tuples
        enriched: list[tuple[ParsedSignal, str, dict[str, Any], str]] = []
        for signal in group:
            text = signal.evidence_text or signal.raw_text or signal.normalized_text
            if not text:
                continue
            m = extract_measurement(text)
            if not m:
                continue  # No measurable condition → cannot be an effect conflict
            subject = find_subject(text) or "unknown"
            # The "effect_text" is the original text MINUS the matched condition raw substring.
            # We do this so that two evidence snippets that share the same condition but describe
            # different outcomes will compare as different.
            raw_cond = m.get("raw") or ""
            effect_text = text.replace(raw_cond, " ").strip() if raw_cond else text
            effect_text_norm = fn_normalize(effect_text)
            if not effect_text_norm:
                continue
            enriched.append((signal, subject, m, effect_text_norm))

        # Pairwise compare within group
        for i, (left, subj_a, m_a, eff_a) in enumerate(enriched):
            for right, subj_b, m_b, eff_b in enriched[i + 1 :]:
                if left.item_id == right.item_id:
                    continue

                # REQUIRE a real identified subject on both sides
                if not subj_a or subj_a == "unknown" or not subj_b or subj_b == "unknown":
                    continue
                if subj_a != subj_b:
                    continue

                # Same parameter type AND same value AND same unit → SAME CONDITION
                if m_a.get("type") != m_b.get("type"):
                    continue
                val_a = float(m_a.get("value", 0))
                val_b = float(m_b.get("value", 0))
                if abs(val_a - val_b) > 0.001:
                    continue  # Different values → that's a numeric_mismatch, not effect_conflict
                if (m_a.get("unit") or "") != (m_b.get("unit") or ""):
                    continue  # Different units → unit_mismatch territory

                # Same condition → compare effects
                if eff_a == eff_b:
                    continue  # Same effect text → no conflict (just duplication)

                # Same condition, different effect text → REAL CONFLICT
                subject_label = subj_a if subj_a != "unknown" else subj_b or "unknown"
                param_name = m_a.get("name") or m_a.get("type") or "parameter"
                unit = m_a.get("unit") or ""
                confidence = 85  # High confidence — this is the canonical conflict type

                item = self._build_contradiction(
                    contradiction_type=ContradictionType.effect_conflict,
                    signals=[left, right],
                    reason=(
                        f"effect_conflict: '{subject_label}' at {param_name}={val_a} {unit} "
                        f"→ different outcomes described"
                    ).strip(),
                    confidence=confidence,
                    severity=severity_from_confidence(confidence),
                )
                try:
                    item.contradiction_signature = (
                        f"effect_conflict|{fn_normalize(subject_label)}|{param_name}|{val_a}|{unit or 'null'}"
                    )
                    item.parameter_name = param_name
                    item.parameter_type = m_a.get("type")
                    item.subject_text = subject_label
                except Exception:
                    pass
                items.append(item)
        return items

    def _build_contradiction(
        self,
        *,
        contradiction_type: ContradictionType,
        signals: list[ParsedSignal],
        reason: str,
        confidence: float,
        severity: str,
    ) -> dict[str, Any]:
        source_document_id = next((signal.source_document_id for signal in signals if signal.source_document_id), None)
        slice_id = next((signal.slice_id for signal in signals if signal.slice_id), None)
        page = next((signal.page for signal in signals if signal.page is not None), None)
        conflicting_item_ids = unique([signal.item_id for signal in signals])
        evidence_texts = unique([signal.evidence_text or signal.raw_text or signal.normalized_text for signal in signals if signal.evidence_text or signal.raw_text or signal.normalized_text])
        source_item_ids = unique([item for signal in signals for item in signal.source_item_ids])
        target_item_ids = unique([item for signal in signals for item in signal.target_item_ids])
        item = ContradictionItem(
            contradiction_type=contradiction_type,
            status=ContradictionStatus.conflict_candidate,
            severity=ContradictionSeverity(severity),
            confidence=clamp_score(confidence),
            confidence_level=confidence_level(confidence),
            conflict_reason=reason,
            required_review=True,
            suggested_next_action="send_to_expert_review",
            source_document_id=source_document_id,
            slice_id=slice_id,
            page=page,
            conflicting_item_ids=conflicting_item_ids,
            evidence_texts=evidence_texts,
            resolution={},
            source_item_ids=source_item_ids,
            target_item_ids=target_item_ids,
            source_labels=[signal.item_type for signal in signals],
        )
        dedupe_key = (
            contradiction_type.value,
            source_document_id,
            slice_id,
            page,
            tuple(conflicting_item_ids),
            tuple(evidence_texts),
        )
        return {"item": item, "dedupe_key": dedupe_key}

    def _build_record(self, payload: EvaluateContradictionsRequest, items: list[ContradictionItem]) -> ContradictionDocumentRecord:
        document_id = payload.document_id or payload.artifact_id or f"doc-{uuid4().hex[:8]}"
        by_slice: dict[str, int] = defaultdict(int)
        by_page: dict[str, int] = defaultdict(int)
        type_counts: Counter[str] = Counter(item.contradiction_type.value for item in items)
        severity_counts: Counter[str] = Counter(item.severity.value for item in items)
        status_counts: Counter[str] = Counter(item.status.value for item in items)
        for item in items:
            if item.slice_id:
                by_slice[item.slice_id] += 1
            if item.page is not None:
                by_page[str(item.page)] += 1
        return ContradictionDocumentRecord(
            document_id=document_id,
            artifact_id=payload.artifact_id,
            source_path=payload.source_path,
            filename=payload.filename,
            request_id=payload.extra.get("request_id"),
            contradiction_count=len(items),
            contradiction_type_counts=dict(type_counts),
            severity_counts=dict(severity_counts),
            status_counts=dict(status_counts),
            required_review=True if items else True,
            items=items,
            by_slice=dict(by_slice),
            by_page=dict(by_page),
            source_metadata=dict(payload.extra),
        )

    def _document_confidence(self, record: ContradictionDocumentRecord) -> float | None:
        if not record.items:
            return None
        return sum(item.confidence for item in record.items) / len(record.items)

    def _aggregate_counts(self, summaries: list[dict[str, Any]], key: str) -> dict[str, int]:
        aggregate: Counter[str] = Counter()
        for summary in summaries:
            counts = summary.get(key)
            if isinstance(counts, dict):
                aggregate.update({str(name): int(value or 0) for name, value in counts.items()})
        return dict(aggregate)
