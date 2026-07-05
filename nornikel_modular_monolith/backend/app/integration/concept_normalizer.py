"""Universal concept normalizer — loads rules from external JSON dictionaries.

NO HARDCODE of specific entities. All term mappings are in:
  - concept_normalizer_data/aliases.json   (term equivalence)
  - concept_normalizer_data/units.json     (unit normalization)
  - concept_normalizer_data/formulas.json  (chemical formula normalization)

Architecture:
  concept_normalizer/
    concept_normalizer.py          ← this file (orchestrator)
    concept_normalizer_data/
      aliases.json                  ← add new terms here
      units.json                    ← add new units here
      formulas.json                 ← add new formulas here

How to add a new term WITHOUT changing code:
  1. Open concept_normalizer_data/aliases.json
  2. Add an entry:
     {
       "canonical": "lithium",
       "canonical_type": "Material",
       "aliases": ["Li", "литий", "Литий", "LITHIUM"],
       "synonyms": ["lithium metal"]
     }
  3. Save — the normalizer picks it up on next load.

How canonical_id works:
  - Each alias entry has a canonical form (e.g. "nickel")
  - canonical_id = "term:{canonical}" (e.g. "term:nickel")
  - When normalizing, if input matches an alias → returns canonical form + canonical_id

How equivalence is checked:
  - are_equivalent(a, b) normalizes both, then checks:
    1. Direct match after Unicode+case normalization
    2. Alias lookup: both map to same canonical?
    3. Transliteration: Cyrillic↔Latin
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# === Data directory ===
_DATA_DIR = Path(__file__).parent / "concept_normalizer_data"

# === Transliteration (BGN/PCGN standard, built once) ===
_CYR_TO_LAT: dict[str, str] = {}
_LAT_TO_CYR: dict[str, str] = {}

def _build_transliteration_tables():
    base_pairs = {
        'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'e',
        'ж': 'zh', 'з': 'z', 'и': 'i', 'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm',
        'н': 'n', 'о': 'o', 'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u',
        'ф': 'f', 'х': 'kh', 'ц': 'ts', 'ч': 'ch', 'ш': 'sh', 'щ': 'shch',
        'ъ': '', 'ы': 'y', 'ь': '', 'э': 'e', 'ю': 'yu', 'я': 'ya',
    }
    for cyr, lat in base_pairs.items():
        _CYR_TO_LAT[cyr] = lat
        _CYR_TO_LAT[cyr.upper()] = lat.capitalize() if lat else ''
        if lat:
            _LAT_TO_CYR[lat] = cyr
            _LAT_TO_CYR[lat[0].upper() + lat[1:]] = cyr.upper()

_build_transliteration_tables()

def transliterate_to_latin(text: str) -> str:
    result = []
    for char in text:
        if char in _CYR_TO_LAT:
            result.append(_CYR_TO_LAT[char])
        else:
            result.append(char)
    return ''.join(result)

def is_cyrillic(text: str) -> bool:
    return any('\u0400' <= c <= '\u04FF' for c in text)

def is_latin(text: str) -> bool:
    return any('\u0041' <= c <= '\u005A' or '\u0061' <= c <= '\u007A' for c in text)


# === External dictionary loaders (cached) ===

_aliases_cache: dict[str, dict[str, Any]] | None = None  # alias_lower → entry
_canonical_cache: dict[str, str] | None = None           # canonical_lower → canonical
_units_cache: list[dict] | None = None
_formulas_cache: list[dict] | None = None
_formula_generic: dict | None = None
_subscript_map: dict | None = None


def _load_aliases() -> dict[str, dict[str, Any]]:
    """Load aliases from external JSON. Returns alias_lower → entry mapping."""
    global _aliases_cache, _canonical_cache
    if _aliases_cache is not None:
        return _aliases_cache

    _aliases_cache = {}
    _canonical_cache = {}
    aliases_file = _DATA_DIR / "aliases.json"
    if not aliases_file.exists():
        return _aliases_cache

    try:
        data = json.loads(aliases_file.read_text(encoding="utf-8"))
        for entry in data.get("aliases", []):
            canonical = entry.get("canonical", "")
            if not canonical:
                continue
            canonical_id = f"term:{canonical}"
            # Index all aliases
            for alias in entry.get("aliases", []):
                _aliases_cache[alias.lower().strip()] = {
                    "canonical": canonical,
                    "canonical_id": canonical_id,
                    "canonical_type": entry.get("canonical_type", "Unknown"),
                    "aliases": entry.get("aliases", []),
                    "synonyms": entry.get("synonyms", []),
                }
            # Also index canonical itself
            _aliases_cache[canonical.lower().strip()] = {
                "canonical": canonical,
                "canonical_id": canonical_id,
                "canonical_type": entry.get("canonical_type", "Unknown"),
                "aliases": entry.get("aliases", []),
                "synonyms": entry.get("synonyms", []),
            }
            _canonical_cache[canonical.lower().strip()] = canonical
    except Exception as e:
        print(f"[concept_normalizer] Failed to load aliases: {e}")

    return _aliases_cache


def _load_units() -> list[dict]:
    """Load unit normalization rules from external JSON."""
    global _units_cache
    if _units_cache is not None:
        return _units_cache

    _units_cache = []
    units_file = _DATA_DIR / "units.json"
    if not units_file.exists():
        return _units_cache

    try:
        data = json.loads(units_file.read_text(encoding="utf-8"))
        for unit in data.get("units", []):
            flags = re.IGNORECASE if unit.get("case_insensitive", True) else 0
            _units_cache.append({
                "pattern": re.compile(unit["pattern"], flags),
                "canonical": unit["canonical"],
            })
    except Exception as e:
        print(f"[concept_normalizer] Failed to load units: {e}")

    return _units_cache


def _load_formulas() -> tuple[list[dict], dict, dict]:
    """Load formula normalization rules from external JSON."""
    global _formulas_cache, _formula_generic, _subscript_map
    if _formulas_cache is not None:
        return _formulas_cache, _formula_generic, _subscript_map

    _formulas_cache = []
    _formula_generic = None
    _subscript_map = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")

    formulas_file = _DATA_DIR / "formulas.json"
    if not formulas_file.exists():
        return _formulas_cache, _formula_generic, _subscript_map

    try:
        data = json.loads(formulas_file.read_text(encoding="utf-8"))
        for formula in data.get("formulas", []):
            flags = re.IGNORECASE if formula.get("case_insensitive", True) else 0
            _formulas_cache.append({
                "pattern": re.compile(formula["pattern"], flags),
                "canonical": formula["canonical"],
            })
        # Generic element + number pattern
        generic_pattern = data.get("generic_element_pattern")
        if generic_pattern:
            _formula_generic = re.compile(generic_pattern)
    except Exception as e:
        print(f"[concept_normalizer] Failed to load formulas: {e}")

    return _formulas_cache, _formula_generic, _subscript_map


def reload_dictionaries():
    """Force reload of all dictionaries (use after editing JSON files)."""
    global _aliases_cache, _canonical_cache, _units_cache, _formulas_cache, _formula_generic
    _aliases_cache = None
    _canonical_cache = None
    _units_cache = None
    _formulas_cache = None
    _formula_generic = None
    _load_aliases()
    _load_units()
    _load_formulas()


# === Normalization functions ===

def normalize_case(text: str) -> str:
    """ALL-CAPS → Title-case for non-acronyms (length > 2, alpha only)."""
    if not text:
        return text
    if text.isupper() and len(text) > 2 and text.isalpha():
        return text.capitalize()
    return text


def normalize_chemical_formula(text: str) -> str:
    """Normalize chemical formulas using external rules."""
    formulas, generic, sub_map = _load_formulas()
    for rule in formulas:
        text = rule["pattern"].sub(rule["canonical"], text)
    if generic and sub_map:
        def _sub(m):
            return f"{m.group(1)}{m.group(2).translate(sub_map)}"
        text = generic.sub(_sub, text)
    return text


def normalize_units(text: str) -> str:
    """Normalize units using external rules."""
    for rule in _load_units():
        text = rule["pattern"].sub(rule["canonical"], text)
    return text


def lookup_alias(text: str) -> dict[str, Any] | None:
    """Look up text — first in Wikidata (live API, file-cached), then in
    local aliases.json (manual fallback for terms Wikidata doesn't have).

    Returns a dict with keys:
      - canonical: str (canonical form, e.g. "nickel")
      - canonical_id: str (e.g. "wikidata:Q744" or "term:nickel")
      - canonical_type: str (Material/Process/Equipment/etc.)
      - aliases: list[str] (all known aliases in EN + RU)
      - synonyms: list[str] (for backwards compat — same as aliases)
      - source: str ("wikidata" or "aliases.json")
      - qcode: str | None (Wikidata Q-code if source is wikidata)
      - properties: dict (Wikidata properties if available)
      - description: str (Wikidata description if available)
    """
    if not text:
        return None
    text_lower = text.lower().strip()
    if not text_lower:
        return None

    # ---- Pass 1: Wikidata lookup (live API + file cache) ----
    # Wikidata is the primary source — covers any term with a Q-code.
    # The aliases.json file becomes a fallback for domain-specific terms
    # that Wikidata doesn't have (e.g.Heap leaching variants).
    try:
        from app.integration.wikidata_client import lookup_term
        # Detect language: Cyrillic → ru, else en
        language = "ru" if is_cyrillic(text) else "en"
        wd_entry = lookup_term(text, language=language)
        if wd_entry:
            # Flatten aliases across languages for backwards compatibility
            flat_aliases: list[str] = []
            for lang, lang_aliases in (wd_entry.get("aliases_by_lang") or {}).items():
                for a in lang_aliases:
                    if a and a not in flat_aliases:
                        flat_aliases.append(a)
            # Make sure canonical is in aliases
            canonical = wd_entry.get("canonical", "")
            if canonical and canonical not in flat_aliases:
                flat_aliases.insert(0, canonical)
            return {
                "canonical": canonical,
                "canonical_id": wd_entry.get("canonical_id") or f"wikidata:{wd_entry.get('qcode')}",
                "canonical_type": wd_entry.get("canonical_type") or "Unknown",
                "aliases": flat_aliases,
                "synonyms": flat_aliases,
                "source": "wikidata",
                "qcode": wd_entry.get("qcode"),
                "properties": wd_entry.get("properties") or {},
                "description": wd_entry.get("description", ""),
            }
    except Exception as e:
        # Wikidata lookup failed (network error, etc.) — fall through to local
        print(f"[concept_normalizer] Wikidata lookup failed for {text!r}: {e}")

    # ---- Pass 2: local aliases.json (fallback) ----
    aliases = _load_aliases()
    # Direct lookup
    entry = aliases.get(text_lower)
    if entry:
        return {**entry, "source": "aliases.json", "qcode": None, "properties": {}, "description": ""}
    # Try transliteration (Cyrillic → Latin)
    if is_cyrillic(text):
        trans = transliterate_to_latin(text).lower().strip()
        entry = aliases.get(trans)
        if entry:
            return {**entry, "source": "aliases.json", "qcode": None, "properties": {}, "description": ""}
    return None


# === Main normalization ===

@dataclass(frozen=True)
class NormalizationResult:
    original: str
    normalized: str
    canonical_id: str | None = None
    canonical_type: str | None = None
    normalizations_applied: list[str] = field(default_factory=list)
    matched_alias: bool = False
    transliterated: bool = False

    @property
    def changed(self) -> bool:
        return self.original != self.normalized


def normalize_concept(text: str, *, aggressive: bool = False) -> NormalizationResult:
    """Universal concept normalization using external dictionaries."""
    if not text:
        return NormalizationResult(original=text, normalized=text)

    applied: list[str] = []
    result = text
    canonical_id = None
    canonical_type = None
    matched_alias = False
    transliterated = False

    # 1. Check aliases FIRST (highest priority)
    alias_entry = lookup_alias(text)
    if alias_entry:
        result = alias_entry["canonical"]
        canonical_id = alias_entry["canonical_id"]
        canonical_type = alias_entry["canonical_type"]
        matched_alias = True
        applied.append("alias_lookup")
        return NormalizationResult(
            original=text,
            normalized=result,
            canonical_id=canonical_id,
            canonical_type=canonical_type,
            normalizations_applied=applied,
            matched_alias=True,
        )

    # 2. Unicode NFKD normalization
    original = result
    result = unicodedata.normalize('NFKD', result)
    result = ''.join(c for c in result if not unicodedata.combining(c))
    if result != original:
        applied.append('unicode_nfkd')

    # 3. Whitespace normalization
    original = result
    result = ' '.join(result.split())
    if result != original:
        applied.append('whitespace')

    # 4. Case normalization
    original = result
    result = normalize_case(result)
    if result != original:
        applied.append('case')

    # 5. Chemical formula normalization
    original = result
    result = normalize_chemical_formula(result)
    if result != original:
        applied.append('chemical_formula')

    # 6. Unit normalization
    original = result
    result = normalize_units(result)
    if result != original:
        applied.append('unit')

    # 7. Optional transliteration
    if aggressive and is_cyrillic(result) and not is_latin(result):
        original = result
        result = transliterate_to_latin(result)
        if result != original:
            applied.append('cyrillic_to_latin')
            transliterated = True

    return NormalizationResult(
        original=text,
        normalized=result,
        canonical_id=canonical_id,
        canonical_type=canonical_type,
        normalizations_applied=applied,
        matched_alias=matched_alias,
        transliterated=transliterated,
    )


def normalize_concept_simple(text: str) -> str:
    """Simple wrapper returning just the normalized string."""
    return normalize_concept(text).normalized


def are_equivalent(text_a: str, text_b: str) -> bool:
    """Check if two concepts are equivalent using aliases + transliteration."""
    if not text_a or not text_b:
        return text_a == text_b

    # Check aliases — if both map to same canonical_id (Wikidata Q-code or term:)
    # they're equivalent. Using canonical_id is stronger than canonical text
    # because Wikidata assigns a unique Q-code per concept regardless of language.
    entry_a = lookup_alias(text_a)
    entry_b = lookup_alias(text_b)
    if entry_a and entry_b:
        # Prefer canonical_id comparison (Wikidata Q-code wins)
        id_a = entry_a.get("canonical_id")
        id_b = entry_b.get("canonical_id")
        if id_a and id_b and id_a == id_b:
            return True
        # Fall back to canonical text comparison
        if entry_a["canonical"] == entry_b["canonical"]:
            return True

    # Normalize both
    norm_a = normalize_concept_simple(text_a).lower().strip()
    norm_b = normalize_concept_simple(text_b).lower().strip()
    if norm_a == norm_b:
        return True

    # Transliteration equivalence
    if is_cyrillic(text_a):
        trans_a = transliterate_to_latin(text_a).lower().strip()
        if trans_a == norm_b:
            return True
    if is_cyrillic(text_b):
        trans_b = transliterate_to_latin(text_b).lower().strip()
        if trans_b == norm_a:
            return True

    return False


def find_canonical_form(candidates: list[str]) -> str:
    """Find the best canonical form among equivalent concepts."""
    if not candidates:
        return ''
    if len(candidates) == 1:
        return normalize_concept_simple(candidates[0])

    # Check if any has an alias entry
    for c in candidates:
        entry = lookup_alias(c)
        if entry:
            return entry["canonical"]

    # Score each
    normalized = [normalize_concept_simple(c) for c in candidates]
    best = normalized[0]
    best_score = -1
    for candidate in normalized:
        score = 0
        if candidate == candidate.capitalize():
            score += 10
        if is_latin(candidate) and not is_cyrillic(candidate):
            score += 5
        if any(c in '₀₁₂₃₄₅₆₇₈₉' for c in candidate):
            score += 3
        score += min(len(candidate), 20)
        if not candidate.isupper():
            score += 5
        if score > best_score:
            best_score = score
            best = candidate
    return best


def get_dictionary_stats() -> dict[str, Any]:
    """Return stats about loaded dictionaries (for debugging/UI)."""
    aliases = _load_aliases()
    units = _load_units()
    formulas, _, _ = _load_formulas()
    return {
        "aliases_count": len(aliases),
        "units_count": len(units),
        "formulas_count": len(formulas),
        "data_dir": str(_DATA_DIR),
        "dictionaries": ["aliases.json", "units.json", "formulas.json"],
    }
