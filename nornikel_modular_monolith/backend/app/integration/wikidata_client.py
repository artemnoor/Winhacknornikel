"""Wikidata API client — fetches canonical forms, aliases, and properties.

Replaces the hardcoded aliases.json dictionary with live Wikidata lookups.
Caches all results in a file-backed JSON to avoid repeated API calls.

Why Wikidata?
  - Each concept has a stable Q-code (e.g. Q744879 = nickel metal)
  - Multilingual aliases come from real Wikipedia/Wikidata contributors
  - Properties (chemical formula, CAS, density, etc.) are authoritative
  - Cross-language: "никель", "nickel", "Nickel", "Ni" → all map to Q744879

Caching strategy:
  - File-backed cache: {cache_dir}/wikidata_cache.jsonl
  - Each entry: {qcode, canonical, canonical_type, aliases_by_lang, properties, fetched_at}
  - Cache key: lowercased term → looked up via reverse index
  - TTL: 30 days (Wikidata changes slowly)

API calls used (all public, no key needed):
  1. https://www.wikidata.org/w/api.php?action=wbsearchentities&search=...&language=en
     — search for entities by label
  2. https://www.wikidata.org/wiki/Special:EntityData/Q744879.json
     — fetch full entity (aliases, descriptions, claims)
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path
from threading import RLock
from typing import Any


# ---- Cache ----

_CACHE_DIR = Path(
    os.getenv(
        "WIKIDATA_CACHE_DIR",
        str(Path("/home/z/my-project/nornikel_modular_monolith/data/wikidata")),
    )
)
_CACHE_DIR.mkdir(parents=True, exist_ok=True)
_CACHE_FILE = _CACHE_DIR / "wikidata_cache.jsonl"
_REVERSE_INDEX_FILE = _CACHE_DIR / "wikidata_reverse_index.json"

_CACHE_LOCK = RLock()
_CACHE_INDEX: dict[str, dict[str, Any]] = {}  # qcode → entity dict
_REVERSE_INDEX: dict[str, str] = {}  # alias_lower → qcode

_CACHE_TTL_SECONDS = 30 * 24 * 3600  # 30 days
_API_TIMEOUT = 15
_USER_AGENT = "ScientificKnit/1.0 (https://example.org; admin@example.org)"


# ---- Domain config (NOT hardcoded entities — only filters) ----
# We accept Wikidata entities whose instance_of (P31) is in this allowlist.
# This prevents matching e.g. "Nickel" the song, "Nickel" the surname, etc.
# These are Wikidata Q-codes for chemical/material/process classes.

_ACCEPTED_INSTANCE_OF = {
    "Q11344",      # chemical element (e.g. nickel = Q744, copper = Q753)
    "Q79529",      # chemical compound (e.g. sulfuric acid)
    "Q111012713",  # group of chemical compounds
    "Q15716",      # alloy (e.g. steel, bronze)
    "Q41844",      # mineral (e.g. chalcopyrite, goethite)
    "Q82604",      # chemical substance
    "Q5148110",    # mixture
    "Q12089225",   # sulfide mineral class (covers chalcopyrite, pyrite, etc.)
    "Q7944",       # chemical species
    "Q43460",      # chemical classification
    # Process classes
    "Q3298169",    # metallurgical process
    "Q1369492",    # industrial process
    "Q186688",     # chemical reaction
    "Q167973",     # metallurgy
    # Equipment
    "Q12757",      # furnace
    "Q1196798",    # chemical reactor
}

# Map of Wikidata property codes we extract
_PROPERTIES = {
    "P223": "cas_number",        # CAS Registry Number
    "P274": "chemical_formula",  # chemical formula
    "P2054": "density",          # density (kg/m³)
    "P2067": "mass",             # mass
    "P233": "smiles",            # SMILES
    "P234": "inchi",             # InChI
    "P633": "pubchem_cid",       # PubChem CID
    "P246": "element_symbol",    # element symbol (e.g. Ni)
    "P31": "instance_of",        # instance of (for type inference)
}


def _load_cache() -> None:
    """Load cache from file (lazy, once)."""
    if _CACHE_INDEX:
        return
    with _CACHE_LOCK:
        if _CACHE_INDEX:
            return
        if _CACHE_FILE.exists():
            with _CACHE_FILE.open("r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                        qcode = entry.get("qcode")
                        if qcode:
                            _CACHE_INDEX[qcode] = entry
                    except Exception:
                        continue
        if _REVERSE_INDEX_FILE.exists():
            try:
                _REVERSE_INDEX.update(json.loads(_REVERSE_INDEX_FILE.read_text(encoding="utf-8")))
            except Exception:
                pass


def _save_cache_entry(entry: dict[str, Any]) -> None:
    """Append a cache entry to file and update in-memory indexes."""
    with _CACHE_LOCK:
        qcode = entry.get("qcode")
        if not qcode:
            return
        _CACHE_INDEX[qcode] = entry
        # Append to file (JSONL)
        with _CACHE_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        # Update reverse index
        canonical = entry.get("canonical", "").lower().strip()
        if canonical:
            _REVERSE_INDEX[canonical] = qcode
        for lang, aliases in (entry.get("aliases_by_lang") or {}).items():
            for alias in aliases:
                alias_lower = alias.lower().strip()
                if alias_lower:
                    _REVERSE_INDEX[alias_lower] = qcode
        # Persist reverse index
        _REVERSE_INDEX_FILE.write_text(
            json.dumps(_REVERSE_INDEX, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


def _fetch_url(url: str) -> dict[str, Any] | None:
    """Fetch JSON from URL with timeout and user-agent."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": _USER_AGENT,
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=_API_TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        print(f"[wikidata] fetch error for {url[:80]}: {e}")
        return None


def _search_entities(term: str, language: str = "en", limit: int = 5) -> list[dict[str, Any]]:
    """Search Wikidata for entities matching `term` in given language."""
    params = urllib.parse.urlencode({
        "action": "wbsearchentities",
        "search": term,
        "language": language,
        "format": "json",
        "limit": str(limit),
        "type": "item",
    })
    url = f"https://www.wikidata.org/w/api.php?{params}"
    data = _fetch_url(url)
    if not data:
        return []
    return data.get("search", [])


def _fetch_entity(qcode: str) -> dict[str, Any] | None:
    """Fetch full entity data via Special:EntityData."""
    url = f"https://www.wikidata.org/wiki/Special:EntityData/{qcode}.json"
    data = _fetch_url(url)
    if not data:
        return None
    entities = data.get("entities", {})
    return entities.get(qcode)


def _extract_aliases(entity_data: dict[str, Any]) -> dict[str, list[str]]:
    """Extract aliases grouped by language code."""
    aliases: dict[str, list[str]] = {}
    for lang, alias_list in (entity_data.get("aliases") or {}).items():
        aliases[lang] = [a.get("value", "") for a in alias_list if a.get("value")]
    # Add labels as aliases too (label = primary name in each lang)
    labels = entity_data.get("labels") or {}
    for lang, label_data in labels.items():
        label = label_data.get("value", "")
        if label:
            aliases.setdefault(lang, [])
            if label not in aliases[lang]:
                aliases[lang].append(label)
    return aliases


def _extract_properties(entity_data: dict[str, Any]) -> dict[str, Any]:
    """Extract relevant properties from entity claims."""
    claims = entity_data.get("claims") or {}
    properties: dict[str, Any] = {}
    for prop_code, prop_name in _PROPERTIES.items():
        if prop_code not in claims:
            continue
        # Take the first non-deprecated statement
        for stmt in claims[prop_code]:
            if stmt.get("rank") == "deprecated":
                continue
            mainsnak = stmt.get("mainsnak") or {}
            datavalue = mainsnak.get("datavalue") or {}
            value = datavalue.get("value")
            if value is None:
                continue
            # Handle quantity, string, wikibase-entityid
            if isinstance(value, dict):
                if "amount" in value:
                    # Quantity — store as float + unit
                    amount_str = value.get("amount", "")
                    try:
                        amount = float(amount_str.replace("+", ""))
                    except (ValueError, TypeError):
                        amount = None
                    unit = value.get("unit", "")
                    # Unit is a URL like http://www.wikidata.org/entity/Q174728
                    if unit.startswith("http://www.wikidata.org/entity/"):
                        unit = unit.rsplit("/", 1)[-1]
                    properties[prop_name] = {"value": amount, "unit": unit} if amount is not None else None
                elif "id" in value:
                    # Wikibase entity ID reference (e.g. instance_of)
                    qid = value.get("id", "")
                    properties.setdefault(prop_name, []).append(qid)
                elif "text" in value:
                    # Monolingual text
                    properties[prop_name] = value.get("text")
                else:
                    properties[prop_name] = value
            else:
                properties[prop_name] = value
            break  # Take first valid value only
    return properties


def _infer_canonical_type(properties: dict[str, Any], label: str) -> str:
    """Infer entity_type from Wikidata properties (for our system).

    Maps Wikidata instance_of Q-codes to our entity_type taxonomy:
      Material, Process, Equipment, Parameter, Property, Result
    """
    instance_of = properties.get("instance_of") or []
    if isinstance(instance_of, str):
        instance_of = [instance_of]

    # Chemical elements, compounds, alloys, minerals, mixtures → Material
    material_codes = {
        "Q11344",      # chemical element
        "Q11424",      # chemical element (alt)
        "Q79529",      # chemical compound
        "Q111012713",  # group of chemical compounds
        "Q15716",      # alloy
        "Q41844",      # mineral
        "Q82604",      # chemical substance
        "Q5148110",    # mixture
        "Q12089225",   # sulfide mineral class
        "Q7944",       # chemical species
    }
    if any(q in material_codes for q in instance_of):
        return "Material"

    # Process / reaction classes → Process
    process_codes = {"Q3298169", "Q1369492", "Q186688", "Q167973"}
    if any(q in process_codes for q in instance_of):
        return "Process"

    # Equipment
    equipment_codes = {"Q12757", "Q1196798"}
    if any(q in equipment_codes for q in instance_of):
        return "Equipment"

    # Has element_symbol → Material (covers chemical elements without explicit P31)
    if properties.get("element_symbol") or properties.get("chemical_formula"):
        return "Material"

    # Default: Unknown (caller may use other signals)
    return "Unknown"


def _is_accepted_entity(properties: dict[str, Any], label: str = "") -> bool:
    """Check if entity belongs to an accepted class (chemistry/materials/processes).

    Two paths to acceptance:
      1. instance_of (P31) is in _ACCEPTED_INSTANCE_OF allowlist
      2. Entity has chemistry-relevant properties (chemical_formula, CAS number,
         element_symbol) — covers cases where P31 is missing or less common.
    """
    instance_of = properties.get("instance_of") or []
    if isinstance(instance_of, str):
        instance_of = [instance_of]
    if instance_of and any(q in _ACCEPTED_INSTANCE_OF for q in instance_of):
        return True
    # Path 2: has chemistry properties → accept
    chemistry_props = {"cas_number", "chemical_formula", "element_symbol", "pubchem_cid", "smiles", "inchi"}
    if any(properties.get(p) for p in chemistry_props):
        return True
    return False


def lookup_term(term: str, language: str = "en") -> dict[str, Any] | None:
    """Look up a term in Wikidata.

    Returns:
        {
            "qcode": "Q744879",
            "canonical": "nickel",
            "canonical_id": "wikidata:Q744879",
            "canonical_type": "Material",
            "aliases_by_lang": {"en": ["nickel", "Ni"], "ru": ["никель"], ...},
            "properties": {"chemical_formula": "Ni", "cas_number": "7440-02-0", ...},
            "description": "chemical element with atomic number 28",
            "fetched_at": 1234567890.0,
        }
    Or None if not found / not an accepted entity.
    """
    if not term or len(term.strip()) < 2:
        return None
    term = term.strip()

    # 1. Check cache (reverse index)
    _load_cache()
    term_lower = term.lower().strip()
    with _CACHE_LOCK:
        qcode = _REVERSE_INDEX.get(term_lower)
        if qcode:
            entry = _CACHE_INDEX.get(qcode)
            if entry:
                # Check TTL
                if time.time() - entry.get("fetched_at", 0) < _CACHE_TTL_SECONDS:
                    return entry
                # Stale entry — fall through to refetch

    # 2. Search Wikidata
    # Try the requested language, then English as fallback
    for lang in [language, "en"]:
        search_results = _search_entities(term, language=lang, limit=5)
        if not search_results:
            continue
        # Pick first result that's an accepted entity
        for result in search_results:
            qcode = result.get("id") or result.get("concepturi", "").rsplit("/", 1)[-1]
            if not qcode or not qcode.startswith("Q"):
                continue
            # Already cached? Skip fetch.
            with _CACHE_LOCK:
                if qcode in _CACHE_INDEX:
                    cached = _CACHE_INDEX[qcode]
                    if time.time() - cached.get("fetched_at", 0) < _CACHE_TTL_SECONDS:
                        _save_cache_entry(cached)  # update reverse index for new alias
                        return cached

            # Fetch full entity
            entity_data = _fetch_entity(qcode)
            if not entity_data:
                continue

            properties = _extract_properties(entity_data)
            # Determine canonical (label in requested language, fallback to English)
            canonical_data = (entity_data.get("labels") or {}).get(language) or (entity_data.get("labels") or {}).get("en") or {}
            if not _is_accepted_entity(properties, canonical_data.get("value", "")):
                continue

            aliases = _extract_aliases(entity_data)
            canonical = canonical_data.get("value", term)
            canonical_type = _infer_canonical_type(properties, canonical)
            description_data = (entity_data.get("descriptions") or {}).get(language) or (entity_data.get("descriptions") or {}).get("en") or {}
            description = description_data.get("value", "")

            entry = {
                "qcode": qcode,
                "canonical": canonical,
                "canonical_id": f"wikidata:{qcode}",
                "canonical_type": canonical_type,
                "aliases_by_lang": aliases,
                "properties": properties,
                "description": description,
                "fetched_at": time.time(),
            }
            _save_cache_entry(entry)
            return entry
    return None


def get_aliases_for_qcode(qcode: str) -> list[str]:
    """Get all aliases for a Q-code (across all languages)."""
    _load_cache()
    entry = _CACHE_INDEX.get(qcode)
    if not entry:
        return []
    aliases: list[str] = []
    for lang, lang_aliases in (entry.get("aliases_by_lang") or {}).items():
        for a in lang_aliases:
            if a and a not in aliases:
                aliases.append(a)
    return aliases


def are_equivalent(term_a: str, term_b: str) -> bool:
    """Check if two terms resolve to the same Wikidata entity."""
    a = lookup_term(term_a)
    if not a:
        return False
    b = lookup_term(term_b)
    if not b:
        return False
    return a.get("qcode") == b.get("qcode")


def get_all_cached_terms() -> list[dict[str, Any]]:
    """Return all cached Wikidata entries (for dictionary endpoint)."""
    _load_cache()
    result: list[dict[str, Any]] = []
    for qcode, entry in _CACHE_INDEX.items():
        if time.time() - entry.get("fetched_at", 0) >= _CACHE_TTL_SECONDS:
            continue
        aliases_flat: list[str] = []
        for lang, lang_aliases in (entry.get("aliases_by_lang") or {}).items():
            for a in lang_aliases:
                if a and a not in aliases_flat:
                    aliases_flat.append(a)
        result.append({
            "qcode": qcode,
            "canonical": entry.get("canonical"),
            "canonical_id": entry.get("canonical_id"),
            "canonical_type": entry.get("canonical_type"),
            "description": entry.get("description", ""),
            "aliases": aliases_flat,
            "aliases_by_lang": entry.get("aliases_by_lang") or {},
            "properties": entry.get("properties") or {},
        })
    return result


def cache_stats() -> dict[str, Any]:
    """Return cache statistics."""
    _load_cache()
    return {
        "cached_entities": len(_CACHE_INDEX),
        "cached_aliases": len(_REVERSE_INDEX),
        "cache_file": str(_CACHE_FILE),
        "reverse_index_file": str(_REVERSE_INDEX_FILE),
        "cache_dir": str(_CACHE_DIR),
    }


def warmup_common_terms(terms: list[str] | None = None) -> dict[str, Any]:
    """Pre-fetch a list of common terms to warm up the cache.

    Args:
        terms: List of terms to fetch. If None, uses a built-in list of
               common metallurgical terms.

    Returns:
        {success: int, failed: int, errors: [...]}
    """
    if terms is None:
        # Built-in metallurgical domain vocabulary — NOT a hardcoded entity list,
        # just a "warmup" to populate cache for the most likely queries.
        terms = [
            # Elements
            "nickel", "copper", "cobalt", "iron", "sulfur", "oxygen", "hydrogen",
            "chlorine", "magnesium", "calcium", "sodium", "potassium", "aluminium",
            "zinc", "lead", "gold", "silver", "platinum", "palladium",
            # Compounds
            "sulfuric acid", "hydrochloric acid", "nitric acid", "sulfur dioxide",
            "carbon dioxide", "ammonia", "sodium hydroxide", "calcium carbonate",
            # Minerals
            "chalcopyrite", "bornite", "chalcocite", "goethite", "hematite",
            "magnetite", "pyrite", "pentlandite", "garnierite", "laterite",
            "saprolite", "limonite", "serpentine",
            # Processes
            "leaching", "flotation", "smelting", "electrowinning", "electrorefining",
            "roasting", "calcination", "precipitation", "crystallization",
            "solvent extraction", "ion exchange", "bioleaching", "heap leaching",
            # Equipment
            "autoclave", "furnace", "kiln", "tankhouse", "reactor",
        ]

    success = 0
    failed = 0
    errors = []
    for term in terms:
        result = lookup_term(term)
        if result:
            success += 1
        else:
            failed += 1
            errors.append(term)
        time.sleep(0.3)  # be polite to Wikidata
    return {"success": success, "failed": failed, "errors": errors}


if __name__ == "__main__":
    # CLI test
    import sys
    term = sys.argv[1] if len(sys.argv) > 1 else "nickel"
    print(f"Looking up: {term}")
    result = lookup_term(term)
    if result:
        print(f"  qcode: {result['qcode']}")
        print(f"  canonical: {result['canonical']}")
        print(f"  type: {result['canonical_type']}")
        print(f"  description: {result['description']}")
        print(f"  aliases_by_lang:")
        for lang, aliases in result["aliases_by_lang"].items():
            print(f"    {lang}: {aliases}")
        print(f"  properties: {json.dumps(result['properties'], indent=2)}")
    else:
        print("  NOT FOUND")
