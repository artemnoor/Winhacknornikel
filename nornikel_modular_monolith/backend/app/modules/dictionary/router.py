"""Dictionary module — exposes the term dictionary (Wikidata + aliases.json)
as an API for the frontend.

Endpoints:
  GET  /api/v1/dictionary/stats
       — cache stats, total terms, source breakdown
  GET  /api/v1/dictionary/terms
       — list all cached terms with aliases, types, sources
  GET  /api/v1/dictionary/terms/{term_id}
       — single term detail with full aliases + properties + usage in documents
  POST /api/v1/dictionary/lookup
       — look up a single term (queries Wikidata live if not cached)
  POST /api/v1/dictionary/warmup
       — pre-fetch a list of common terms to warm up the cache

The dictionary aggregates:
  - Wikidata cached entries (live API results, file-backed cache)
  - Local aliases.json (manually curated fallback)
  - Entity usage from the documents module (which documents use each term)
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field


class LookupRequest(BaseModel):
    term: str = Field(..., description="Term to look up")
    language: str = Field("en", description="Language hint (en/ru/etc.)")


class WarmupRequest(BaseModel):
    terms: list[str] = Field(..., description="List of terms to pre-fetch")


def get_dictionary_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/dictionary", tags=["dictionary"])

    @router.get("/stats")
    def stats() -> dict:
        """Return cache statistics + total term count."""
        try:
            from app.integration.wikidata_client import cache_stats, get_all_cached_terms
            from app.integration.concept_normalizer import get_dictionary_stats
            wd_stats = cache_stats()
            wd_terms = get_all_cached_terms()
            local_stats = get_dictionary_stats()
            return {
                "status": "ok",
                "data": {
                    "wikidata": {
                        "cached_entities": wd_stats.get("cached_entities", 0),
                        "cached_aliases": wd_stats.get("cached_aliases", 0),
                    },
                    "local_aliases": {
                        "aliases_count": local_stats.get("aliases_count", 0),
                    },
                    "total_terms": len(wd_terms) + local_stats.get("aliases_count", 0),
                    "wikidata_terms": len(wd_terms),
                    "local_terms": local_stats.get("aliases_count", 0),
                },
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}

    @router.get("/terms")
    def list_terms() -> dict:
        """List all cached terms (Wikidata + local aliases.json)."""
        try:
            from app.integration.wikidata_client import get_all_cached_terms
            from app.integration.concept_normalizer import _load_aliases

            # Wikidata terms
            wd_terms = get_all_cached_terms()
            terms: list[dict[str, Any]] = []
            for t in wd_terms:
                terms.append({
                    "canonical": t.get("canonical"),
                    "canonical_id": t.get("canonical_id"),
                    "qcode": t.get("qcode"),
                    "canonical_type": t.get("canonical_type"),
                    "source": "wikidata",
                    "description": t.get("description", ""),
                    "aliases": t.get("aliases", []),
                    "aliases_by_lang": t.get("aliases_by_lang", {}),
                    "properties": t.get("properties", {}),
                })

            # Local aliases.json terms (dedup against wikidata)
            wd_canonicals = {t.get("canonical", "").lower() for t in wd_terms if t.get("canonical")}
            local_aliases = _load_aliases()
            seen_local_canonicals: set[str] = set()
            for alias_lower, entry in local_aliases.items():
                canonical = entry.get("canonical", "")
                if not canonical or canonical.lower() in wd_canonicals or canonical.lower() in seen_local_canonicals:
                    continue
                seen_local_canonicals.add(canonical.lower())
                terms.append({
                    "canonical": canonical,
                    "canonical_id": entry.get("canonical_id", f"term:{canonical}"),
                    "qcode": None,
                    "canonical_type": entry.get("canonical_type", "Unknown"),
                    "source": "aliases.json",
                    "description": "",
                    "aliases": entry.get("aliases", []),
                    "aliases_by_lang": {},
                    "properties": {},
                })

            return {
                "status": "ok",
                "data": {
                    "total": len(terms),
                    "wikidata_count": len(wd_terms),
                    "local_count": len(seen_local_canonicals),
                    "terms": terms,
                },
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}

    @router.get("/terms/{term_id}")
    def get_term(term_id: str, request: Request) -> dict:
        """Get a single term's detail by Q-code or canonical name.

        Also scans all documents for entities matching this term and returns
        usage info: which documents, which pages, how many occurrences.
        """
        try:
            from app.integration.wikidata_client import (
                get_all_cached_terms, lookup_term,
                _fetch_entity, _extract_aliases, _extract_properties, _infer_canonical_type,
            )
            from app.integration.concept_normalizer import _load_aliases

            term_entry: dict[str, Any] | None = None
            # Q-code lookup
            if term_id.upper().startswith("Q") and term_id[1:].isdigit():
                for t in get_all_cached_terms():
                    if t.get("qcode") == term_id:
                        term_entry = t
                        break
                if not term_entry:
                    # Try fetching live
                    entity_data = _fetch_entity(term_id)
                    if entity_data:
                        properties = _extract_properties(entity_data)
                        aliases = _extract_aliases(entity_data)
                        canonical_data = (entity_data.get("labels") or {}).get("en") or {}
                        canonical = canonical_data.get("value", term_id)
                        term_entry = {
                            "qcode": term_id,
                            "canonical": canonical,
                            "canonical_id": f"wikidata:{term_id}",
                            "canonical_type": _infer_canonical_type(properties, canonical),
                            "description": ((entity_data.get("descriptions") or {}).get("en") or {}).get("value", ""),
                            "aliases": [a for lang_aliases in aliases.values() for a in lang_aliases],
                            "aliases_by_lang": aliases,
                            "properties": properties,
                        }
            else:
                # Canonical name lookup — case-insensitive
                term_lower = term_id.lower()
                for t in get_all_cached_terms():
                    if t.get("canonical", "").lower() == term_lower:
                        term_entry = t
                        break
                if not term_entry:
                    # Try aliases.json
                    aliases = _load_aliases()
                    entry = aliases.get(term_lower)
                    if entry:
                        term_entry = {
                            "qcode": None,
                            "canonical": entry.get("canonical"),
                            "canonical_id": entry.get("canonical_id"),
                            "canonical_type": entry.get("canonical_type"),
                            "description": "",
                            "aliases": entry.get("aliases", []),
                            "aliases_by_lang": {},
                            "properties": {},
                        }
                if not term_entry:
                    # Try live Wikidata lookup
                    wd = lookup_term(term_id)
                    if wd:
                        term_entry = {
                            "qcode": wd.get("qcode"),
                            "canonical": wd.get("canonical"),
                            "canonical_id": wd.get("canonical_id"),
                            "canonical_type": wd.get("canonical_type"),
                            "description": wd.get("description", ""),
                            "aliases": [a for lang_aliases in (wd.get("aliases_by_lang") or {}).values() for a in lang_aliases],
                            "aliases_by_lang": wd.get("aliases_by_lang") or {},
                            "properties": wd.get("properties") or {},
                        }

            if not term_entry:
                raise HTTPException(status_code=404, detail=f"Term '{term_id}' not found in dictionary")

            # Scan all documents for entity usage
            data_root = Path(request.app.state.data_root)
            usage = _scan_document_usage(data_root, term_entry)

            return {
                "status": "ok",
                "data": {
                    **term_entry,
                    "usage": usage,
                },
            }
        except HTTPException:
            raise
        except Exception as e:
            return {"status": "error", "error": str(e)}

    @router.post("/lookup")
    def lookup(payload: LookupRequest) -> dict:
        """Look up a single term — queries Wikidata live if not cached."""
        try:
            from app.integration.wikidata_client import lookup_term
            result = lookup_term(payload.term, language=payload.language)
            if not result:
                return {"status": "ok", "data": None, "message": f"Term '{payload.term}' not found"}
            return {"status": "ok", "data": result}
        except Exception as e:
            return {"status": "error", "error": str(e)}

    @router.post("/warmup")
    def warmup(payload: WarmupRequest) -> dict:
        """Pre-fetch a list of terms to warm up the Wikidata cache."""
        try:
            from app.integration.wikidata_client import warmup_common_terms
            result = warmup_common_terms(payload.terms)
            return {"status": "ok", "data": result}
        except Exception as e:
            return {"status": "error", "error": str(e)}

    return router


def _scan_document_usage(data_root: Path, term_entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Scan all documents for entities matching this term.

    Returns list of:
      {document_id, filename, entity_id, raw_text, page, slice_id, confidence, status}
    """
    usage: list[dict[str, Any]] = []
    canonical = (term_entry.get("canonical") or "").lower()
    aliases = [a.lower() for a in term_entry.get("aliases", []) if a]
    canonical_id = term_entry.get("canonical_id")
    qcode = term_entry.get("qcode")

    # All unique search terms (lowercased)
    search_terms = set()
    if canonical:
        search_terms.add(canonical)
    for a in aliases:
        if a and len(a) >= 2:
            search_terms.add(a)
    if not search_terms:
        return usage

    entities_dir = data_root / "entities"
    if not entities_dir.exists():
        return usage

    documents_dir = data_root / "documents"
    doc_filenames: dict[str, str] = {}
    docs_index = documents_dir / "documents.json"
    if docs_index.exists():
        try:
            docs_data = json.loads(docs_index.read_text(encoding="utf-8"))
            for doc in docs_data.get("items", []):
                doc_filenames[doc.get("document_id", "")] = doc.get("filename", "")
        except Exception:
            pass

    for doc_dir in entities_dir.iterdir():
        if not doc_dir.is_dir():
            continue
        doc_id = doc_dir.name
        ent_file = doc_dir / "entities.json"
        if not ent_file.exists():
            continue
        try:
            ent_data = json.loads(ent_file.read_text(encoding="utf-8"))
        except Exception:
            continue
        for ent in ent_data.get("items", []):
            raw_text = (ent.get("raw_text") or "").lower()
            ent_canonical_id = ent.get("canonical_id") or ""
            # Match by canonical_id (strongest)
            if canonical_id and ent_canonical_id == canonical_id:
                pass
            elif raw_text and raw_text in search_terms:
                pass
            else:
                continue
            usage.append({
                "document_id": doc_id,
                "filename": doc_filenames.get(doc_id, doc_id),
                "entity_id": ent.get("entity_id"),
                "raw_text": ent.get("raw_text"),
                "entity_type": ent.get("entity_type"),
                "page": ent.get("page"),
                "slice_id": ent.get("slice_id"),
                "confidence": ent.get("confidence"),
                "status": ent.get("status"),
            })
    return usage
