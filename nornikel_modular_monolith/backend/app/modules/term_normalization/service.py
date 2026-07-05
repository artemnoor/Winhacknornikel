from __future__ import annotations

from typing import Any

from .adapters import (
    MatchOutcome,
    best_fuzzy_score,
    combine_slice_text,
    guess_language,
    lemmatize_russian_phrase,
    normalize_for_match,
    normalize_unit_candidate,
    normalize_unit_text,
    score_from_ratio,
)
from .config import TermNormalizationSettings
from .repository import TermDictionaryEntry, TermDictionaryNotFoundError, TermDictionaryRepository
from .response import ModuleResponse, build_response
from .schemas import (
    NormalizationMode,
    NormalizationResultData,
    NormalizationStatus,
    NormalizedTermItem,
    NormalizedUnitItem,
    NormalizeTermsRequest,
    NormalizeTextRequest,
    TermDictionaryEntryData,
    TermDictionaryListData,
    TermDictionarySummary,
    TermNormalizationMockData,
    TermNormalizationRunRequest,
    TermNormalizationStatusData,
)


class TermNormalizationService:
    def __init__(
        self,
        repository: TermDictionaryRepository,
        settings: TermNormalizationSettings | None = None,
    ) -> None:
        self.repository = repository
        self.settings = settings or TermNormalizationSettings()

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "module": self.settings.module_name,
                "healthy": True,
                "mode": "real" if self.settings.use_real_term_normalization else "mock",
            },
        )

    def status(self) -> ModuleResponse:
        counts = self.repository.count()
        return build_response(
            status="ok",
            version=self.settings.version,
            data=TermNormalizationStatusData(
                mode="real" if self.settings.use_real_term_normalization else "mock",
                dictionaries_dir=str(self.settings.dictionaries_dir),
                dictionaries_count=counts["dictionaries"],
                entries_count=counts["entries"],
                terms_count=counts["terms"],
                units_count=counts["units"],
                dependencies=[
                    "fastapi",
                    "pydantic",
                    "pytest",
                    "rapidfuzz",
                    "pint",
                    "pymorphy3",
                ],
            ).model_dump(mode="json"),
            debug={"repository": self.repository.__class__.__name__},
        )

    def mock(self) -> ModuleResponse:
        return build_response(
            status="mock",
            version=self.settings.version,
            data=TermNormalizationMockData(
                example={
                    "original_term": "Ni",
                    "normalized_term": "nickel",
                    "canonical_id": "term:nickel",
                    "status": "matched",
                }
            ).model_dump(mode="json"),
            debug={"mode": "demo"},
        )

    def run(self, payload: TermNormalizationRunRequest) -> ModuleResponse:
        if payload.text:
            return self.normalize_text(
                NormalizeTextRequest(
                    text=payload.text,
                    slices=payload.slices,
                    terms=payload.terms,
                    language_hint=payload.language_hint,
                    mode=payload.mode,
                    fallback_to_mock=payload.fallback_to_mock,
                    extra=payload.extra,
                )
            )
        if payload.terms:
            return self.normalize_terms(
                NormalizeTermsRequest(
                    terms=payload.terms,
                    language_hint=payload.language_hint,
                    mode=payload.mode,
                    fallback_to_mock=payload.fallback_to_mock,
                    extra=payload.extra,
                )
            )
        if payload.fallback_to_mock:
            return self.mock()
        return build_response(
            status="failed",
            version=self.settings.version,
            errors=["No text or terms were provided for normalization."],
        )

    def normalize_text(self, payload: NormalizeTextRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = NormalizeTextRequest(**kwargs)

        combined_text = combine_slice_text(payload.text, payload.slices)
        raw_terms = list(payload.terms)
        raw_terms.extend(self._extract_candidates_from_text(combined_text))
        result = self._normalize_terms(raw_terms, payload.language_hint.value, payload.mode.value, source_text=combined_text)
        return build_response(
            status="real",
            version=self.settings.version,
            data=NormalizationResultData(
                mode=payload.mode.value,
                language_hint=payload.language_hint.value,
                source_length=len(combined_text),
                normalized_terms_count=len(result["items"]),
                normalized_units=result["normalized_units"],
                items=result["items"],
            ).model_dump(mode="json"),
            confidence=result["confidence"],
            debug={
                "matched": len(result["items"]),
                "mode": payload.mode.value,
            },
        )

    def normalize_terms(self, payload: NormalizeTermsRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = NormalizeTermsRequest(**kwargs)

        result = self._normalize_terms(payload.terms, payload.language_hint.value, payload.mode.value)
        return build_response(
            status="real",
            version=self.settings.version,
            data=NormalizationResultData(
                mode=payload.mode.value,
                language_hint=payload.language_hint.value,
                normalized_terms_count=len(result["items"]),
                normalized_units=result["normalized_units"],
                items=result["items"],
            ).model_dump(mode="json"),
            confidence=result["confidence"],
            debug={
                "matched": len(result["items"]),
                "mode": payload.mode.value,
            },
        )

    def get_dictionaries(self) -> ModuleResponse:
        items = [
            TermDictionarySummary(
                dictionary_id=item["dictionary_id"],
                name=item["name"],
                kind=item["kind"],
                description=item.get("description"),
                entry_count=item["entry_count"],
                source_path=item["source_path"],
            )
            for item in self.repository.list_dictionaries()
        ]
        return build_response(
            status="ok",
            version=self.settings.version,
            data=TermDictionaryListData(count=len(items), items=items).model_dump(mode="json"),
        )

    def get_term(self, term_id: str) -> TermDictionaryEntryData:
        entry = self.repository.get_term(term_id)
        if entry is None:
            raise TermDictionaryNotFoundError(term_id)
        return TermDictionaryEntryData(
            dictionary_id=entry.dictionary_id,
            name=entry.dictionary_name,
            kind=entry.kind,
            description=entry.description,
            canonical_id=entry.canonical_id,
            canonical_term=entry.canonical_term,
            term_type=entry.term_type,
            language=entry.language,
            aliases=entry.aliases,
            synonyms=entry.synonyms,
            domain_tags=entry.domain_tags,
            normalized_unit=entry.normalized_unit,
            source_path=entry.source_path,
        )

    def _normalize_terms(
        self,
        terms: list[str],
        language_hint: str,
        mode: str,
        *,
        source_text: str | None = None,
    ) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        normalized_units: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        confidence_scores: list[float] = []

        for raw_term in terms:
            candidate = str(raw_term).strip()
            if not candidate:
                continue
            outcome = self._normalize_one(candidate, language_hint, mode)
            item = self._outcome_to_item(outcome, candidate, language_hint, source_text=source_text)
            dedupe_key = (item["canonical_id"], item["original_term"])
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            items.append(item)
            confidence_scores.append(item["confidence"])
            if item["term_type"] == "unit":
                normalized_units.append(
                    NormalizedUnitItem(
                        original_unit=item["original_term"],
                        normalized_unit=item["normalized_term"],
                        canonical_id=item["canonical_id"],
                        confidence=item["confidence"],
                        matched_rule=item["matched_rule"],
                        matched_dictionary=item.get("matched_dictionary"),
                        confidence_reason=item.get("confidence_reason"),
                    ).model_dump(mode="json")
                )

        average_confidence = sum(confidence_scores) / len(confidence_scores) if confidence_scores else 0.0
        return {
            "items": items,
            "normalized_units": normalized_units,
            "confidence": average_confidence if items else 0.25,
        }

    def _extract_candidates_from_text(self, text: str) -> list[str]:
        candidates: list[str] = []
        aliases = self.repository.all_aliases()

        # Also include Wikidata cached aliases — covers all chemistry terms
        # we've seen before (cache is warmed up at startup or on first lookup).
        # This is a universal improvement: any term in the Wikidata cache
        # becomes a candidate, so we don't miss e.g. "chalcopyrite" just
        # because it's not in our local dictionary.
        try:
            from app.integration.wikidata_client import get_all_cached_terms, _REVERSE_INDEX, _load_cache
            _load_cache()
            wd_aliases = list(_REVERSE_INDEX.keys())
            aliases = list(set(aliases + wd_aliases))
        except Exception as e:
            print(f"[term_normalization] failed to load Wikidata aliases: {e}")

        normalized_text = normalize_for_match(text)
        normalized_unit_text_value = normalize_unit_text(text)

        for alias in aliases:
            normalized_alias = normalize_for_match(alias)
            if normalized_alias:
                import re

                pattern = re.compile(rf"(?<!\w){re.escape(normalized_alias)}(?!\w)", re.IGNORECASE)
                if pattern.search(normalized_text):
                    candidates.append(alias)
            normalized_unit_alias = normalize_unit_text(alias)
            if normalized_unit_alias and normalized_unit_alias != normalized_alias:
                import re

                unit_pattern = re.compile(rf"(?<!\w){re.escape(normalized_unit_alias)}(?!\w)", re.IGNORECASE)
                if unit_pattern.search(normalized_unit_text_value):
                    candidates.append(alias)
        return candidates

    def _normalize_one(self, term: str, language_hint: str, mode: str) -> MatchOutcome:
        language = guess_language(term, language_hint)
        normalized_term = normalize_for_match(term)
        lemmatized_term = lemmatize_russian_phrase(term)
        threshold = self._threshold(mode)

        unit_outcome = self._match_units(term, language)
        if unit_outcome is not None:
            return unit_outcome

        # ---- Wikidata lookup FIRST (primary source) ----
        # Wikidata is authoritative for chemistry/materials terms — it has
        # multilingual aliases, properties (formula, CAS, etc.), and a stable
        # Q-code. Local dictionaries become a fallback for terms Wikidata
        # doesn't cover (e.g.Heap leaching variants).
        try:
            from app.integration.concept_normalizer import lookup_alias
            wd_entry = lookup_alias(term)
            if wd_entry and wd_entry.get("canonical_id", "").startswith("wikidata:"):
                wd_aliases = wd_entry.get("aliases") or []
                wd_synonyms = wd_entry.get("synonyms") or []
                return MatchOutcome(
                    canonical_id=wd_entry.get("canonical_id"),
                    normalized_term=wd_entry.get("canonical", term),
                    term_type=(wd_entry.get("canonical_type") or "unknown").lower(),
                    language=language,
                    confidence=0.90,  # Higher than local dict — Wikidata is authoritative
                    matched_rule="wikidata_match",
                    matched_dictionary="wikidata",
                    matched_alias=term,
                    aliases=wd_aliases,
                    synonyms=wd_synonyms,
                    confidence_reason=f"Matched via Wikidata ({wd_entry.get('qcode')})",
                )
        except Exception as e:
            print(f"[term_normalization] Wikidata lookup failed for {term!r}: {e}")

        best: MatchOutcome | None = None
        best_score = 0.0

        for entry in self.repository.list_entries():
            if entry.term_type == "unit":
                continue
            outcome, score = self._match_entry(entry, term, normalized_term, lemmatized_term, language, mode, threshold)
            if outcome is not None and score >= best_score:
                best = outcome
                best_score = score

        if best is not None:
            return best

        return MatchOutcome(
            canonical_id=f"unknown:{normalized_term or term}",
            normalized_term=term.strip(),
            term_type="unknown",
            language=language,
            confidence=0.20,
            matched_rule="no_match",
            matched_dictionary=None,
            matched_alias=None,
            aliases=[],
            synonyms=[],
            confidence_reason="No dictionary alias or fuzzy match exceeded the selected threshold.",
        )

    def _match_units(self, term: str, language: str) -> MatchOutcome | None:
        normalized_unit, matched_alias, matched_rule = normalize_unit_candidate(term)
        if matched_rule is None:
            return None

        for entry in self.repository.list_entries():
            if entry.term_type != "unit":
                continue
            normalized_aliases = [normalize_unit_text(alias) for alias in [entry.canonical_term, *entry.aliases, *entry.synonyms]]
            if matched_alias is not None and matched_alias in normalized_aliases:
                return MatchOutcome(
                    canonical_id=entry.canonical_id,
                    normalized_term=entry.normalized_unit or entry.canonical_term,
                    term_type=entry.term_type,
                    language=guess_language(term, language),
                    confidence=0.99 if matched_rule == "unit_alias" else 0.91,
                    matched_rule=matched_rule,
                    matched_dictionary=entry.dictionary_id,
                    matched_alias=matched_alias,
                    aliases=entry.aliases,
                    synonyms=entry.synonyms,
                    normalized_unit=entry.normalized_unit or entry.canonical_term,
                    confidence_reason=f"Matched unit alias '{matched_alias}' in dictionary '{entry.dictionary_id}'.",
                )
            if normalize_unit_text(entry.canonical_term) == matched_alias:
                return MatchOutcome(
                    canonical_id=entry.canonical_id,
                    normalized_term=entry.normalized_unit or entry.canonical_term,
                    term_type=entry.term_type,
                    language=guess_language(term, language),
                    confidence=0.99,
                    matched_rule=matched_rule,
                    matched_dictionary=entry.dictionary_id,
                    matched_alias=matched_alias,
                    aliases=entry.aliases,
                    synonyms=entry.synonyms,
                    normalized_unit=entry.normalized_unit or entry.canonical_term,
                    confidence_reason=f"Matched unit alias '{matched_alias}' in dictionary '{entry.dictionary_id}'.",
                )
        return None

    def _match_entry(
        self,
        entry: TermDictionaryEntry,
        original_term: str,
        normalized_term: str,
        lemmatized_term: str,
        language_hint: str,
        mode: str,
        threshold: float,
    ) -> tuple[MatchOutcome | None, float]:
        aliases = [entry.canonical_term, *entry.aliases, *entry.synonyms]
        normalized_aliases = [normalize_for_match(alias) for alias in aliases]
        lemmatized_aliases = [lemmatize_russian_phrase(alias) for alias in aliases]

        for alias, normalized_alias in zip(aliases, normalized_aliases, strict=False):
            if normalized_term == normalized_alias:
                confidence = 0.98 if normalized_term == normalize_for_match(entry.canonical_term) else 0.96
                return (
                    MatchOutcome(
                        canonical_id=entry.canonical_id,
                        normalized_term=entry.normalized_unit or entry.canonical_term,
                        term_type=entry.term_type,
                        language=guess_language(original_term, language_hint),
                        confidence=confidence,
                        matched_rule="exact_alias",
                        matched_dictionary=entry.dictionary_id,
                        matched_alias=alias,
                        aliases=entry.aliases,
                        synonyms=entry.synonyms,
                        normalized_unit=entry.normalized_unit,
                        confidence_reason=f"Exact alias '{alias}' matched dictionary '{entry.dictionary_id}'.",
                    ),
                    confidence,
                )

        if language_hint in {"auto", "ru"}:
            for alias, lemma_alias in zip(aliases, lemmatized_aliases, strict=False):
                if lemmatized_term == lemma_alias:
                    return (
                        MatchOutcome(
                            canonical_id=entry.canonical_id,
                            normalized_term=entry.normalized_unit or entry.canonical_term,
                            term_type=entry.term_type,
                            language=guess_language(original_term, language_hint),
                            confidence=0.94,
                            matched_rule="lemma_alias",
                            matched_dictionary=entry.dictionary_id,
                            matched_alias=alias,
                            aliases=entry.aliases,
                            synonyms=entry.synonyms,
                            normalized_unit=entry.normalized_unit,
                            confidence_reason=f"Russian lemma '{lemma_alias}' matched alias '{alias}' in dictionary '{entry.dictionary_id}'.",
                        ),
                        0.94,
                    )

        if mode == NormalizationMode.strict.value:
            return None, 0.0

        fuzzy_query = lemmatized_term if language_hint in {"auto", "ru"} else normalized_term
        best_alias, best_score = best_fuzzy_score(fuzzy_query, normalized_aliases)
        if best_alias is None:
            return None, 0.0

        if best_score < threshold:
            return None, best_score

        best_alias_index = normalized_aliases.index(best_alias)
        matched_alias = aliases[best_alias_index]
        confidence = score_from_ratio(best_score, base=0.45 if mode == NormalizationMode.balanced.value else 0.40, scale=0.55)
        return (
            MatchOutcome(
                canonical_id=entry.canonical_id,
                normalized_term=entry.normalized_unit or entry.canonical_term,
                term_type=entry.term_type,
                language=guess_language(original_term, language_hint),
                confidence=confidence,
                matched_rule="fuzzy_alias",
                matched_dictionary=entry.dictionary_id,
                matched_alias=matched_alias,
                aliases=entry.aliases,
                synonyms=entry.synonyms,
                normalized_unit=entry.normalized_unit,
                confidence_reason=f"Fuzzy match {best_score:.2f} against alias '{matched_alias}' in dictionary '{entry.dictionary_id}'.",
            ),
            best_score,
        )

    def _outcome_to_item(
        self,
        outcome: MatchOutcome,
        original_term: str,
        language_hint: str,
        *,
        source_text: str | None = None,
    ) -> dict[str, Any]:
        status = NormalizationStatus.unknown if outcome.term_type == "unknown" else NormalizationStatus.matched
        normalized_term = outcome.normalized_term if status == NormalizationStatus.matched else original_term.strip()
        normalized_item = NormalizedTermItem(
            original_term=original_term,
            normalized_term=normalized_term,
            canonical_id=outcome.canonical_id,
            term_type=outcome.term_type,
            language=outcome.language if outcome.language != "auto" else guess_language(original_term, language_hint),
            confidence=outcome.confidence,
            status=status,
            matched_rule=outcome.matched_rule,
            matched_dictionary=outcome.matched_dictionary,
            matched_alias=outcome.matched_alias,
            aliases=outcome.aliases,
            synonyms=outcome.synonyms,
            normalized_unit=outcome.normalized_unit,
            confidence_reason=outcome.confidence_reason,
            source_text=source_text,
        )
        payload = normalized_item.model_dump(mode="json")
        if normalized_item.term_type == "unit":
            payload["normalized_unit"] = normalized_item.normalized_term
        return payload

    def _threshold(self, mode: str) -> float:
        if mode == NormalizationMode.strict.value:
            return self.settings.fuzzy_threshold_strict
        if mode == NormalizationMode.fuzzy.value:
            return self.settings.fuzzy_threshold_fuzzy
        return self.settings.fuzzy_threshold_balanced
