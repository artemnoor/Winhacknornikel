from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class NormalizationMode(str, Enum):
    strict = "strict"
    balanced = "balanced"
    fuzzy = "fuzzy"


class LanguageHint(str, Enum):
    auto = "auto"
    ru = "ru"
    en = "en"


class NormalizationStatus(str, Enum):
    matched = "matched"
    unknown = "unknown"


class NormalizeTextRequest(BaseModel):
    text: str
    slices: list[dict[str, Any]] = Field(default_factory=list)
    terms: list[str] = Field(default_factory=list)
    language_hint: LanguageHint = LanguageHint.auto
    mode: NormalizationMode = NormalizationMode.balanced
    fallback_to_mock: bool = True
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("text")
    @classmethod
    def _strip_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("text is required")
        return value


class NormalizeTermsRequest(BaseModel):
    terms: list[str] = Field(default_factory=list)
    language_hint: LanguageHint = LanguageHint.auto
    mode: NormalizationMode = NormalizationMode.balanced
    fallback_to_mock: bool = True
    extra: dict[str, Any] = Field(default_factory=dict)


class TermNormalizationRunRequest(BaseModel):
    text: str | None = None
    terms: list[str] = Field(default_factory=list)
    slices: list[dict[str, Any]] = Field(default_factory=list)
    language_hint: LanguageHint = LanguageHint.auto
    mode: NormalizationMode = NormalizationMode.balanced
    fallback_to_mock: bool = True
    extra: dict[str, Any] = Field(default_factory=dict)


class NormalizedTermItem(BaseModel):
    original_term: str
    normalized_term: str
    canonical_id: str
    term_type: str
    language: str
    confidence: float
    status: NormalizationStatus
    matched_rule: str
    matched_dictionary: str | None = None
    matched_alias: str | None = None
    aliases: list[str] = Field(default_factory=list)
    synonyms: list[str] = Field(default_factory=list)
    normalized_unit: str | None = None
    confidence_reason: str | None = None
    source_text: str | None = None


class NormalizedUnitItem(BaseModel):
    original_unit: str
    normalized_unit: str
    canonical_id: str
    confidence: float
    matched_rule: str
    matched_dictionary: str | None = None
    confidence_reason: str | None = None


class NormalizationResultData(BaseModel):
    mode: str
    language_hint: str
    source_length: int = 0
    normalized_terms_count: int = 0
    normalized_units: list[dict[str, Any]] = Field(default_factory=list)
    items: list[dict[str, Any]] = Field(default_factory=list)


class TermDictionarySummary(BaseModel):
    dictionary_id: str
    name: str
    kind: str
    description: str | None = None
    entry_count: int
    source_path: str


class TermDictionaryListData(BaseModel):
    count: int
    items: list[TermDictionarySummary] = Field(default_factory=list)


class TermDictionaryEntryData(BaseModel):
    dictionary_id: str
    name: str
    kind: str
    description: str | None = None
    canonical_id: str
    canonical_term: str
    term_type: str
    language: str
    aliases: list[str] = Field(default_factory=list)
    synonyms: list[str] = Field(default_factory=list)
    domain_tags: list[str] = Field(default_factory=list)
    normalized_unit: str | None = None
    source_path: str


class TermNormalizationStatusData(BaseModel):
    mode: str
    dictionaries_dir: str
    dictionaries_count: int
    entries_count: int
    terms_count: int
    units_count: int
    dependencies: list[str] = Field(default_factory=list)
    supported_modes: list[str] = Field(default_factory=lambda: ["strict", "balanced", "fuzzy"])


class TermNormalizationMockData(BaseModel):
    mode: str = "fallback"
    message: str = "term_normalization module mock response"
    example: dict[str, Any] = Field(default_factory=dict)
