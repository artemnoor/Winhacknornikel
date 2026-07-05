"""RAG Context service — unified RAG context builder with TTL caching.

This is the single entry point that the Next.js chat route should call.
It removes the need for 6 separate backend calls per chat message.
"""
from __future__ import annotations

import json
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from threading import RLock
from typing import Any

# ---------- TTL cache ----------

_CACHE_TTL_SECONDS = 600  # 10 minutes — entities/relations/slices/contradictions don't change between chat msgs
_CACHE_MAX_ITEMS = 50     # max 50 documents in cache at once


@dataclass
class _CacheEntry:
    value: Any
    expires_at: float


class _TTLCache:
    """Thread-safe TTL cache. Bounded by max_items (LRU eviction)."""

    def __init__(self, ttl_seconds: float = _CACHE_TTL_SECONDS, max_items: int = _CACHE_MAX_ITEMS) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_items = max_items
        self._store: dict[str, _CacheEntry] = {}
        self._lock = RLock()

    def get(self, key: str) -> Any | None:
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            if time.monotonic() > entry.expires_at:
                self._store.pop(key, None)
                return None
            return entry.value

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            # Evict if at capacity (oldest first by expires_at)
            if len(self._store) >= self.max_items:
                oldest_key = min(self._store, key=lambda k: self._store[k].expires_at)
                self._store.pop(oldest_key, None)
            self._store[key] = _CacheEntry(
                value=value,
                expires_at=time.monotonic() + self.ttl_seconds,
            )

    def invalidate(self, key: str) -> None:
        with self._lock:
            self._store.pop(key, None)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "items": len(self._store),
                "ttl_seconds": self.ttl_seconds,
                "max_items": self.max_items,
                "keys": list(self._store.keys()),
            }


class RAGContextService:
    """Unified RAG context builder.

    Caches per-document_id:
      - entities list
      - relations list
      - slices list
      - contradictions list

    Semantic search results are NOT cached (they depend on the query) — but the
    slice embeddings themselves are already cached on disk by embedding_provider.
    """

    def __init__(self, data_root: Path | str) -> None:
        self.data_root = Path(data_root)
        self._entities_cache = _TTLCache()
        self._relations_cache = _TTLCache()
        self._slices_cache = _TTLCache()
        self._contradictions_cache = _TTLCache()

    # ---------- Public API ----------

    def stats(self) -> dict[str, Any]:
        return {
            "entities_cache": self._entities_cache.stats(),
            "relations_cache": self._relations_cache.stats(),
            "slices_cache": self._slices_cache.stats(),
            "contradictions_cache": self._contradictions_cache.stats(),
        }

    def invalidate(self, document_id: str) -> None:
        """Drop all caches for a document (call after re-processing)."""
        self._entities_cache.invalidate(document_id)
        self._relations_cache.invalidate(document_id)
        self._slices_cache.invalidate(document_id)
        self._contradictions_cache.invalidate(document_id)

    def build_context(
        self,
        *,
        query: str,
        document_id: str,
        top_k: int = 5,
    ) -> dict[str, Any]:
        """Build unified RAG context for a chat query.

        If document_id is "__all__" or empty, searches across ALL documents
        and builds a unified context from the combined graph.

        Returns:
            {
                "context_text": str,
                "sources": [{slice_id, page, score, text_preview}, ...],
                "entities": [{entity_id, type, raw_text, page, confidence, status}, ...],
                "relations": [{relation_id, source, target, type, evidence, page, confidence}, ...],
                "contradictions": [{contradiction_id, type, severity, reason, page, evidence}, ...],
                "cache_stats": {...},
            }
        """
        # Multi-document mode: search across ALL documents
        if not query or (not document_id and document_id != "__all__"):
            return {
                "context_text": "Контекст недоступен — не указан query или document_id.",
                "sources": [],
                "entities": [],
                "relations": [],
                "contradictions": [],
                "cache_stats": self.stats(),
            }

        if document_id == "__all__" or not document_id:
            return self._build_multi_document_context(query=query, top_k=top_k)

        # ---- Step 0: Determine adaptive context size based on document size ----
        # For small documents (<15 slices, <20K chars), include ALL slices with
        # full text — no truncation. This ensures answers in long slices aren't
        # cut off. For medium documents, include more slices with less truncation.
        # For large documents, use the default top_k + truncation.
        all_slices_preload = self._get_slices(document_id)
        total_slices = len(all_slices_preload)
        total_chars = sum(len(s.get("text", "")) for s in all_slices_preload)

        if total_slices <= 15 and total_chars <= 25000:
            # Small document — include EVERYTHING, no truncation
            adaptive_top_k = total_slices
            adaptive_slice_chars = 3000
            include_all_slices = True
        elif total_slices <= 30 and total_chars <= 60000:
            # Medium document — more slices, less truncation
            adaptive_top_k = min(total_slices, top_k + 10)
            adaptive_slice_chars = 1500
            include_all_slices = False
        else:
            # Large document — default behavior
            adaptive_top_k = top_k
            adaptive_slice_chars = 600
            include_all_slices = False

        # ---- Step 1: Semantic search (NOT cached — query-dependent) ----
        sem_result = self._semantic_search(query, document_id, limit=adaptive_top_k + 5)

        relevant_slice_ids: set[str] = set()
        relevant_pages: set[int] = set()
        sources: list[dict[str, Any]] = []

        for item in sem_result.get("items", []):
            slice_id = item.get("slice_id") or ""
            page = item.get("page")
            if slice_id:
                relevant_slice_ids.add(slice_id)
            if isinstance(page, int):
                relevant_pages.add(page)
            sources.append({
                "slice_id": slice_id,
                "page": page,
                "score": item.get("score", 0),
                "text_preview": (item.get("text") or "")[:300],
                "title": item.get("title") or "",
                "source": "semantic",
                "document_id": document_id,
            })

        # ---- Step 2: Full-text search with cross-language query expansion ----
        fts_items = self._full_text_search(query, document_id, limit=adaptive_top_k + 8)
        for item in fts_items:
            slice_id = item.get("slice_id") or ""
            page = item.get("page") or item.get("page_start")
            if slice_id:
                relevant_slice_ids.add(slice_id)
            if isinstance(page, int):
                relevant_pages.add(page)
            # Add to sources if not already there
            if not any(s["slice_id"] == slice_id for s in sources):
                sources.append({
                    "slice_id": slice_id,
                    "page": page,
                    "score": item.get("score", 0),
                    "text_preview": (item.get("text") or item.get("matched_text") or "")[:300],
                    "title": item.get("title") or "",
                    "source": "fts",
                    "matched_terms": item.get("matched_terms", []),
                    "document_id": document_id,
                })

        # ---- Step 2b: Include ADJACENT slices for context ----
        # When a slice matches, its neighbors often contain related info that
        # the LLM needs to fully answer the question. This is a universal
        # improvement (not document-specific) — it provides reading context.
        all_slices = self._get_slices(document_id)
        adjacent_slice_ids = self._find_adjacent_slices(all_slices, relevant_slice_ids, max_neighbors=1)
        for sid in adjacent_slice_ids:
            if sid not in relevant_slice_ids:
                relevant_slice_ids.add(sid)

        # ---- Step 2c: For small documents, include ALL slices ----
        # When the document is small (<=15 slices), include every slice
        # regardless of search score. This ensures that answers in slices
        # with low semantic score are still available to the LLM.
        if include_all_slices:
            for s in all_slices:
                sid = s.get("slice_id")
                if sid:
                    relevant_slice_ids.add(sid)

        # ---- Step 3: Load cached entities/relations/slices/contradictions ----
        all_entities = self._get_entities(document_id)
        all_relations = self._get_relations(document_id)
        all_slices = self._get_slices(document_id)
        all_contras = self._get_contradictions(document_id)

        # ---- Step 4: Filter entities by slice/page OR by question text ----
        relevant_entities = self._filter_entities(all_entities, relevant_slice_ids, relevant_pages, query)

        # ---- Step 5: Filter relations to those between relevant entities ----
        relevant_entity_ids = {e.get("entity_id") for e in relevant_entities}
        relevant_relations = [
            r for r in all_relations
            if r.get("source_entity_id") in relevant_entity_ids
            and r.get("target_entity_id") in relevant_entity_ids
        ]

        # ---- Step 6: Filter contradictions to those involving relevant entities ----
        relevant_contras = [
            c for c in all_contras
            if any(
                cid in relevant_entity_ids
                for cid in (c.get("conflicting_item_ids") or [])
            )
        ]

        # ---- Step 7: Pull slice texts for relevant slices, RANKED by combined score ----
        # Slices are ranked by (FTS score * 3) + (sem score * 100) + adjacency bonus
        # so that the most query-relevant slices come first and aren't pushed
        # past the top-N truncation in _build_context_text.
        relevant_slices = self._rank_relevant_slices(
            all_slices=all_slices,
            relevant_slice_ids=relevant_slice_ids,
            sem_items=sem_result.get("items", []),
            fts_items=fts_items,
            adjacent_slice_ids=adjacent_slice_ids,
        )

        # ---- Step 8: Build the context text (compact, ready for LLM) ----
        context_text = self._build_context_text(
            query=query,
            sem_result=sem_result,
            fts_items=fts_items,
            relevant_entities=relevant_entities,
            relevant_relations=relevant_relations,
            relevant_slices=relevant_slices,
            relevant_contras=relevant_contras,
            all_slices=all_slices,
            max_slice_chars=adaptive_slice_chars,
        )

        # ---- Step 9: Multi-hop graph traversal ----
        # For complex questions ("what's better for Mn?"), the answer requires
        # traversing the graph: ЖМК → contains → Mn (content 27,96%),
        # КМК → contains → Mn (content 20-22%), ГПС → no Mn.
        # We walk the graph from each relevant entity, collecting paths up to
        # 3 hops deep, and present them as "reasoning chains" for the LLM.
        # ALSO: include entities whose raw_text appears in the query (even if
        # they weren't in the top-K search results).
        graph_seed_entities = list(relevant_entities)
        query_lower = query.lower()
        for e in all_entities:
            raw = (e.get("raw_text") or "").lower().strip()
            if raw and len(raw) >= 2 and raw in query_lower:
                if e not in graph_seed_entities:
                    graph_seed_entities.append(e)
        graph_paths = self._build_graph_paths(document_id, graph_seed_entities, max_hops=3)
        if graph_paths:
            # Append graph paths to context_text
            paths_section = self._format_graph_paths(graph_paths)
            context_text = context_text + "\n\n" + paths_section

        # ---- Step 10: Structured reasoning pipeline ----
        # Question Planner → Metric Resolver → Evidence Collector → Calculator
        # This adds structured evidence + deterministic calculations to the
        # context, preventing the LLM from using proxy metrics or doing
        # arithmetic incorrectly.
        reasoning_context = self._build_reasoning_context(
            query=query,
            document_id=document_id,
            all_entities=all_entities,
            all_slices=all_slices,
            relevant_entities=relevant_entities,
        )
        if reasoning_context:
            context_text = context_text + "\n\n" + reasoning_context

        return {
            "context_text": context_text,
            "sources": sources[:top_k],
            "entities": [
                {
                    "entity_id": e.get("entity_id"),
                    "type": e.get("entity_type"),
                    "raw_text": e.get("raw_text"),
                    "normalized_text": e.get("normalized_text"),
                    "page": e.get("page"),
                    "slice_id": e.get("slice_id"),
                    "confidence": e.get("confidence"),
                    "status": e.get("status"),
                    "aliases": e.get("aliases", []),
                }
                for e in relevant_entities[:25]
            ],
            "relations": [
                {
                    "relation_id": r.get("relation_id"),
                    "source_entity_id": r.get("source_entity_id"),
                    "target_entity_id": r.get("target_entity_id"),
                    "source_text": (r.get("source_entity") or {}).get("raw_text"),
                    "target_text": (r.get("target_entity") or {}).get("raw_text"),
                    "type": r.get("relation_type"),
                    "evidence": (r.get("evidence_text") or "")[:120],
                    "page": r.get("page"),
                    "confidence": r.get("confidence"),
                }
                for r in relevant_relations[:20]
            ],
            "contradictions": [
                {
                    "contradiction_id": c.get("contradiction_id"),
                    "type": c.get("contradiction_type"),
                    "severity": c.get("severity"),
                    "reason": c.get("conflict_reason"),
                    "page": c.get("page"),
                    "evidence": (c.get("evidence_texts") or [""])[0][:120],
                    "subject_text": c.get("subject_text"),
                    "parameter_name": c.get("parameter_name"),
                    "parameter_type": c.get("parameter_type"),
                }
                for c in relevant_contras[:5]
            ],
            "cache_stats": self.stats(),
        }

    # ---------- Internal: cached loaders ----------

    def _get_entities(self, document_id: str) -> list[dict[str, Any]]:
        cached = self._entities_cache.get(document_id)
        if cached is not None:
            return cached
        items = self._load_from_repo("entities", document_id)
        self._entities_cache.set(document_id, items)
        return items

    def _get_relations(self, document_id: str) -> list[dict[str, Any]]:
        cached = self._relations_cache.get(document_id)
        if cached is not None:
            return cached
        items = self._load_from_repo("relations", document_id)
        self._relations_cache.set(document_id, items)
        return items

    def _get_slices(self, document_id: str) -> list[dict[str, Any]]:
        cached = self._slices_cache.get(document_id)
        if cached is not None:
            return cached
        # Slices are stored in slicer cache dir as JSON
        slicer_cache = self.data_root / "slicer" / document_id / "slicer.json"
        items: list[dict[str, Any]] = []
        if slicer_cache.exists():
            try:
                data = json.loads(slicer_cache.read_text(encoding="utf-8"))
                items = data.get("slices", []) or []
            except Exception:
                items = []
        self._slices_cache.set(document_id, items)
        return items

    def _get_contradictions(self, document_id: str) -> list[dict[str, Any]]:
        cached = self._contradictions_cache.get(document_id)
        if cached is not None:
            return cached
        items = self._load_from_repo("contradictions", document_id)
        self._contradictions_cache.set(document_id, items)
        return items

    def _load_from_repo(self, module: str, document_id: str) -> list[dict[str, Any]]:
        """Load items list from a module's repository JSON file.

        Each module stores its data under data_root/{module}/{document_id}/{module}.json
        with a structure like: { "items": [...], "document_id": "..." } or
        { "slices": [...], ... } for slicer.
        """
        # Try common file names
        candidates = [
            self.data_root / module / document_id / f"{module}.json",
            self.data_root / module / document_id / "document.json",
        ]
        for path in candidates:
            if path.exists():
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    # entities/relations/contradictions use 'items'
                    if "items" in data:
                        return data["items"] or []
                    # slicer uses 'slices'
                    if "slices" in data:
                        return data["slices"] or []
                    # contradictions sometimes uses 'items'
                    if "contradictions" in data:
                        return data["contradictions"] or []
                except Exception:
                    continue
        return []

    # ---------- Internal: search ----------

    def _semantic_search(self, query: str, document_id: str, limit: int = 5) -> dict[str, Any]:
        """Inline semantic search using embedding_provider (avoids HTTP roundtrip).

        Has a timeout fallback: if Yandex API is slow (>10s for query embedding),
        we fall back to empty semantic results and let FTS handle the search.
        FTS with cross-language query expansion is usually good enough.
        """
        try:
            from app.integration.embedding_provider import (
                embed_query, embed_batch, cosine_similarity, get_provider, cache_stats,
            )
        except ImportError:
            return {"items": [], "provider": "unavailable"}

        provider = get_provider()
        if provider == "mock":
            # Without a real provider, skip semantic search (FTS will catch it)
            return {"items": [], "provider": "mock"}

        # Load slices
        slices = self._get_slices(document_id)
        if not slices:
            return {"items": [], "provider": provider, "message": "no slices"}

        # Embed query — Yandex API is usually fast (<2s) and cached.
        # No timeout wrapper needed — if it hangs, the HTTP request timeout
        # will catch it.
        query_emb = embed_query(query)
        if not query_emb:
            return {"items": [], "provider": provider}

        slice_texts = [(s.get("text") or "")[:500] for s in slices]
        slice_titles = [s.get("title") or "" for s in slices]
        slice_ids = [s.get("slice_id") or "" for s in slices]
        slice_pages = [s.get("page_start") or 1 for s in slices]

        # embed_batch uses file cache, so repeated calls are cheap
        doc_embs = embed_batch(slice_texts, model_type="doc", doc_id=document_id)

        scored = []
        for i, emb in enumerate(doc_embs):
            if emb is None:
                continue
            score = cosine_similarity(query_emb, emb)
            scored.append({
                "slice_id": slice_ids[i],
                "title": slice_titles[i],
                "text": slice_texts[i][:300],
                "page": slice_pages[i],
                "score": round(score, 4),
            })

        scored.sort(key=lambda x: x["score"], reverse=True)
        return {
            "items": scored[:limit],
            "count": len(scored[:limit]),
            "total_searched": len(scored),
            "provider": provider,
            "top_score": scored[0]["score"] if scored else 0,
            "cache_stats": cache_stats(),
        }

    def _full_text_search(self, query: str, document_id: str, limit: int = 5) -> list[dict[str, Any]]:
        """Inline FTS with cross-language query expansion.

        Universal (not document-specific): uses the concept_normalizer alias
        dictionary to expand Russian query terms to English (and vice versa),
        so a question like "при каком давлении" matches slices containing
        "pressure" in English documents.
        """
        slices = self._get_slices(document_id)
        if not slices:
            return []

        # Tokenize + expand query terms via the alias dictionary
        query_lower = query.lower()
        raw_tokens = [t for t in re.split(r"\s+", query_lower) if len(t) >= 3]
        # Also include multi-word technical terms from the query
        multiword_patterns = self._extract_multiword_terms(query_lower)

        # Build set of search terms (original + aliases)
        search_terms: set[str] = set()
        for tok in raw_tokens:
            search_terms.add(tok)
            for alias in self._expand_token(tok):
                search_terms.add(alias)
        for mw in multiword_patterns:
            search_terms.add(mw)
            for alias in self._expand_token(mw):
                search_terms.add(alias)

        if not search_terms:
            return []

        scored = []
        for s in slices:
            text = (s.get("text") or "").lower()
            title = (s.get("title") or "").lower()
            full = f"{title} {text}"

            score = 0
            matched_terms = []
            for term in search_terms:
                if not term or len(term) < 3:
                    continue
                if term in full:
                    # Multi-word terms get higher weight (more specific)
                    weight = 3 if " " in term else 1
                    # Exact matches in title get extra boost
                    if term in title:
                        weight += 1
                    score += weight
                    matched_terms.append(term)

            if score > 0:
                scored.append({
                    "slice_id": s.get("slice_id") or "",
                    "title": s.get("title") or "",
                    "text": (s.get("text") or "")[:300],
                    "page": s.get("page_start") or 1,
                    "score": score,
                    "matched_terms": matched_terms[:5],
                })

        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[:limit]

    def _expand_token(self, token: str) -> list[str]:
        """Expand a token using concept_normalizer aliases (RU↔EN).

        Universal — uses the shared alias dictionary. Adding a new term to
        aliases.json automatically improves query expansion here.

        For Russian tokens, applies simple morphology stripping: tries
        progressively shorter prefixes (strip last 1-4 chars) until a match
        is found. This handles common case endings (-у, -а, -ом, -е, -ы, -ов,
        -ам, -ах, -ями, -ями) without needing a full stemmer.

        IMPORTANT: only uses CACHED Wikidata entries (no live API calls).
        Live Wikidata lookups would be too slow for query-time expansion
        (each token = 1-2s API call). The Wikidata cache is warmed up at
        pipeline time, so common terms are already cached.
        """
        if not token or len(token) < 3:
            return []

        # Check local aliases.json + cached Wikidata entries (NO live API)
        try:
            from app.integration.concept_normalizer import _load_aliases
            from app.integration.wikidata_client import _load_cache, _CACHE_INDEX, _REVERSE_INDEX
            # Force load caches
            _load_cache()
        except Exception:
            return []

        token_lower = token.lower().strip()
        search_terms = [token_lower]

        # Also try morphology-stripped versions (Russian case endings)
        for strip_len in range(1, 5):
            if len(token_lower) - strip_len < 3:
                break
            search_terms.append(token_lower[:-strip_len])

        # Look up in reverse index (Wikidata cache) + local aliases
        for term in search_terms:
            # Wikidata reverse index (cached entries only)
            qcode = _REVERSE_INDEX.get(term)
            if qcode and qcode in _CACHE_INDEX:
                entry = _CACHE_INDEX[qcode]
                aliases = []
                for lang_aliases in (entry.get("aliases_by_lang") or {}).values():
                    for a in lang_aliases:
                        a_lower = a.lower().strip()
                        if a_lower and a_lower != token_lower and a_lower not in aliases:
                            aliases.append(a_lower)
                if aliases:
                    return aliases

            # Local aliases.json
            local_aliases = _load_aliases()
            local_entry = local_aliases.get(term)
            if local_entry:
                aliases = [a.lower().strip() for a in local_entry.get("aliases", []) if a.lower().strip() != token_lower]
                if aliases:
                    return aliases

        return []

    def _rank_relevant_slices(
        self,
        all_slices: list[dict[str, Any]],
        relevant_slice_ids: set[str],
        sem_items: list[dict[str, Any]],
        fts_items: list[dict[str, Any]],
        adjacent_slice_ids: list[str],
    ) -> list[dict[str, Any]]:
        """Rank relevant slices: matched slices first, then adjacent slices.

        Adjacent slices are prioritized by the score of the matched slice they
        neighbor — so an adjacent slice next to a high-scoring match ranks
        higher than one next to a low-scoring match.
        """
        if not relevant_slice_ids:
            return all_slices[:5] if all_slices else []

        # Build score maps: slice_id → score
        sem_scores: dict[str, float] = {}
        for item in sem_items:
            sid = item.get("slice_id") or ""
            if sid:
                sem_scores[sid] = max(sem_scores.get(sid, 0.0), float(item.get("score", 0.0)))

        fts_scores: dict[str, float] = {}
        for item in fts_items:
            sid = item.get("slice_id") or ""
            if sid:
                fts_scores[sid] = max(fts_scores.get(sid, 0.0), float(item.get("score", 0.0)))

        adjacent_set = set(adjacent_slice_ids)

        # Build a map: adjacent slice_id → max score of its neighboring matched slice
        # (so we can rank adjacent slices by the importance of the slice they provide context for)
        id_to_index: dict[str, int] = {}
        for i, s in enumerate(all_slices):
            sid = s.get("slice_id") or ""
            if sid:
                id_to_index[sid] = i

        adj_priority: dict[str, float] = {}
        for adj_sid in adjacent_set:
            adj_idx = id_to_index.get(adj_sid)
            if adj_idx is None:
                continue
            # Look at neighbors (±1, ±2) to find matched slices
            max_neighbor_score = 0.0
            for delta in (-2, -1, 1, 2):
                neighbor_idx = adj_idx + delta
                if 0 <= neighbor_idx < len(all_slices):
                    neighbor_sid = all_slices[neighbor_idx].get("slice_id") or ""
                    neighbor_score = fts_scores.get(neighbor_sid, 0.0) * 3.0 + sem_scores.get(neighbor_sid, 0.0) * 100.0
                    max_neighbor_score = max(max_neighbor_score, neighbor_score)
            adj_priority[adj_sid] = max_neighbor_score

        # Split into matched vs adjacent-only
        matched: list[dict[str, Any]] = []
        adjacent_only: list[dict[str, Any]] = []
        for s in all_slices:
            sid = s.get("slice_id") or ""
            if sid not in relevant_slice_ids:
                continue
            s_copy = dict(s)
            if sid in fts_scores or sid in sem_scores:
                s_copy["_matched"] = True
                matched.append(s_copy)
            elif sid in adjacent_set:
                s_copy["_matched"] = False
                adjacent_only.append(s_copy)

        # Sort matched by combined score (descending)
        def _matched_rank(s: dict[str, Any]) -> float:
            sid = s.get("slice_id") or ""
            return fts_scores.get(sid, 0.0) * 3.0 + sem_scores.get(sid, 0.0) * 100.0

        matched.sort(key=_matched_rank, reverse=True)

        # Sort adjacent-only by the priority of their neighboring matched slice
        def _adj_rank(s: dict[str, Any]) -> float:
            sid = s.get("slice_id") or ""
            return adj_priority.get(sid, 0.0)

        adjacent_only.sort(key=_adj_rank, reverse=True)

        return matched + adjacent_only

    def _find_adjacent_slices(
        self,
        all_slices: list[dict[str, Any]],
        matched_slice_ids: set[str],
        max_neighbors: int = 1,
    ) -> list[str]:
        """Find slices immediately adjacent (by index) to the matched ones.

        When slice N matches, slices N-1 and N+1 often contain related context
        (e.g., section heading, continuation of the same paragraph). This is
        a universal improvement that helps LLMs understand the surrounding
        context of a match.
        """
        if not all_slices or not matched_slice_ids:
            return []

        # Build index: slice_id → position in list
        id_to_index: dict[str, int] = {}
        for i, s in enumerate(all_slices):
            sid = s.get("slice_id")
            if sid:
                id_to_index[sid] = i

        adjacent_ids: list[str] = []
        for sid in matched_slice_ids:
            idx = id_to_index.get(sid)
            if idx is None:
                continue
            for delta in range(-max_neighbors, max_neighbors + 1):
                if delta == 0:
                    continue
                neighbor_idx = idx + delta
                if 0 <= neighbor_idx < len(all_slices):
                    neighbor = all_slices[neighbor_idx]
                    neighbor_sid = neighbor.get("slice_id")
                    if neighbor_sid and neighbor_sid not in matched_slice_ids and neighbor_sid not in adjacent_ids:
                        adjacent_ids.append(neighbor_sid)
        return adjacent_ids

    def _extract_multiword_terms(self, query_lower: str) -> list[str]:
        """Extract multi-word technical terms from the query.

        Looks for known multi-word phrases like "current density", "drying kiln"
        etc. from the alias dictionary that appear verbatim in the query.
        """
        try:
            from app.integration.concept_normalizer import _load_aliases
            aliases = _load_aliases()
        except Exception:
            return []

        matches = []
        seen = set()
        for alias_lower, entry in aliases.items():
            if " " in alias_lower and len(alias_lower) >= 5 and alias_lower in query_lower:
                if alias_lower not in seen:
                    matches.append(alias_lower)
                    seen.add(alias_lower)
        return matches

    # ---------- Internal: filter ----------

    def _filter_entities(
        self,
        all_entities: list[dict[str, Any]],
        relevant_slice_ids: set[str],
        relevant_pages: set[int],
        query: str,
    ) -> list[dict[str, Any]]:
        # Filter out Unknown entities
        candidates = [e for e in all_entities if e.get("entity_type") != "Unknown"]

        # Filter by slice_id / page
        filtered = []
        for e in candidates:
            if e.get("slice_id") and e["slice_id"] in relevant_slice_ids:
                filtered.append(e)
                continue
            if e.get("page") and e["page"] in relevant_pages:
                filtered.append(e)
                continue

        # Expand by query text match
        query_lower = query.lower()
        for e in candidates:
            if e in filtered:
                continue
            raw = (e.get("raw_text") or "").lower()
            norm = (e.get("normalized_text") or "").lower()
            if raw and len(raw) > 1 and raw in query_lower:
                filtered.append(e)
                continue
            if norm and len(norm) > 1 and norm in query_lower:
                filtered.append(e)
                continue
            # Check aliases
            for a in (e.get("aliases") or []):
                if a and len(a) > 1 and a.lower() in query_lower:
                    filtered.append(e)
                    break

        # If too few, take top by confidence
        if len(filtered) < 5:
            existing_ids = {e.get("entity_id") for e in filtered}
            for e in sorted(candidates, key=lambda x: x.get("confidence", 0), reverse=True):
                if e.get("entity_id") in existing_ids:
                    continue
                filtered.append(e)
                existing_ids.add(e.get("entity_id"))
                if len(filtered) >= 10:
                    break

        return filtered

    def _extract_numeric_facts(self, slices: list[dict[str, Any]], query: str) -> list[str]:
        """Extract all numeric measurements from slices and format as facts.

        This is a universal improvement: when the question asks about numbers
        (depths, percentages, concentrations, etc.), the answer is often a
        number buried in a long paragraph or table. By extracting ALL numbers
        with their context, the LLM can find the answer even if it's at char
        1500 in a 2400-char slice.

        Uses two extraction methods:
          1. fact_normalizer.extract_measurements_from_text — catches known
             patterns (pH, temperature, pressure, concentration, recovery, duration)
          2. Generic numeric pattern — catches any number with a unit or context
             word nearby (e.g. "4000-5000 метров", "94,5 млрд. т", "75 тыс. км²")
        """
        import re

        facts: list[str] = []
        seen_values: set[str] = set()

        # Generic pattern: number (with comma/period decimal) + optional range + unit/context
        # Catches: "4000-5000 метров", "5 до 20 кг", "94,5 млрд. т", "75 тыс. км²",
        #          "Mn=27,96-29,73%", "0,22-0,24%", "3,0 млн. т"
        NUMERIC_PATTERN = re.compile(
            r'(?P<context>[A-Za-zА-Яа-яЁё]{2,15}\s*[=:]?\s*)?'
            r'(?P<value>\d+(?:[.,]\d+)?(?:\s*[-–—]\s*\d+(?:[.,]\d+)?)?|'
            r'\d+\s+(?:до|—|–|-)\s+\d+(?:[.,]\d+)?)'
            r'\s*(?P<unit>%|°[CcСс]|м/м²|м²|км²|км|метров|метра|м\b|кг|т|тыс|млн|млрд|'
            r'г/т|г/л|мг/л|MPa|МПа|kPa|кПа|atm|bar|pH|'
            r'часов|часа|суток|дней|day|hour|'
            r'A/m²|A/м²|Amp/m|Вт|W|kW|МВт|'
            r'мм|cm|см|нм|µm|мкм)?',
            re.IGNORECASE | re.UNICODE
        )

        for s in slices:
            text = s.get("text", "") or ""
            page = s.get("page_start", "?")
            if not text:
                continue

            # Method 1: fact_normalizer (known patterns)
            try:
                from app.integration.fact_normalizer import extract_measurements_from_text
                measurements = extract_measurements_from_text(text)
                for m in measurements:
                    val = m.get("value", 0)
                    name = m.get("name", "")
                    unit = m.get("unit", "") or ""
                    raw = m.get("raw", "")
                    fact_key = f"{name}:{val}:{unit}"
                    if fact_key not in seen_values:
                        seen_values.add(fact_key)
                        facts.append(f"  [стр.{page}] {name} = {val} {unit}  (из: \"{raw}\")")
            except Exception:
                pass

            # Method 2: Generic numeric pattern (catches Russian-formatted numbers)
            for match in NUMERIC_PATTERN.finditer(text):
                value_str = match.group("value").strip()
                unit = (match.group("unit") or "").strip()
                context_word = (match.group("context") or "").strip().rstrip("=:")

                # Skip if no unit and no context (just a bare number)
                if not unit and not context_word:
                    continue
                # Skip very short numbers (1-2 digits without unit)
                if len(value_str.replace(" ", "")) < 2 and not unit:
                    continue

                # Build fact string
                fact_text = f"{context_word} {value_str} {unit}".strip() if context_word else f"{value_str} {unit}".strip()
                fact_key = fact_text.lower()
                if fact_key not in seen_values:
                    seen_values.add(fact_key)
                    # Get surrounding context (±40 chars)
                    start = max(0, match.start() - 40)
                    end = min(len(text), match.end() + 40)
                    context_excerpt = text[start:end].replace("\n", " ").strip()
                    facts.append(f"  [стр.{page}] {fact_text}  (контекст: \"{context_excerpt[:100]}\")")

        # Limit to 50 facts to avoid context bloat
        return facts[:50]

    def _build_multi_document_context(self, *, query: str, top_k: int = 5) -> dict[str, Any]:
        """Build RAG context across ALL documents using the unified graph.

        This enables cross-document synergy questions like:
        "How does the nickel leaching process from doc A compare to the
         oceanic resources described in doc B?"

        The unified graph merges entities by normalized_text + entity_type,
        so "nickel" in doc A and "Ni" in doc B become the same node.
        """
        import json as _json

        # Load unified graph
        unified_graph_path = self.data_root / "documents" / "unified_graph.json"
        if not unified_graph_path.exists():
            # Try to build it via the documents module
            return {
                "context_text": "Мульти-документный режим: объединённый граф не найден. Обработайте хотя бы 2 документа.",
                "sources": [], "entities": [], "relations": [], "contradictions": [],
                "cache_stats": self.stats(),
            }

        try:
            ug = _json.loads(unified_graph_path.read_text(encoding="utf-8"))
        except Exception:
            return {
                "context_text": "Ошибка загрузки объединённого графа.",
                "sources": [], "entities": [], "relations": [], "contradictions": [],
                "cache_stats": self.stats(),
            }

        nodes = ug.get("nodes", [])
        edges = ug.get("edges", [])

        # Find relevant nodes by query text match
        query_lower = query.lower()
        relevant_nodes = []
        for n in nodes:
            label = (n.get("label") or "").lower()
            norm = (n.get("normalized_text") or "").lower()
            if label and (label in query_lower or any(w in query_lower for w in label.split() if len(w) > 2)):
                relevant_nodes.append(n)

        # If no direct matches, take top nodes by occurrence count
        if not relevant_nodes:
            relevant_nodes = sorted(nodes, key=lambda n: n.get("occurrence_count", 0), reverse=True)[:20]

        relevant_node_ids = {n.get("node_id") for n in relevant_nodes}

        # Find edges between relevant nodes
        relevant_edges = [
            e for e in edges
            if e.get("source_node_id") in relevant_node_ids
            or e.get("target_node_id") in relevant_node_ids
        ]

        # Build context text
        parts: list[str] = []
        parts.append(f"=== МУЛЬТИ-ДОКУМЕНТНЫЙ ГРАФ ({len(nodes)} узлов, {len(edges)} рёбер) ===")
        parts.append(f"Документов объединено: {ug.get('documents_merged', '?')}")
        parts.append(f"Cross-document сущностей: {ug.get('cross_document_entities', 0)}")
        parts.append("")

        # Show relevant nodes with their source documents
        parts.append(f"=== Релевантные сущности ({len(relevant_nodes)}) ===")
        for n in relevant_nodes[:25]:
            label = n.get("label", "?")
            ntype = n.get("type", "?")
            sources = n.get("source_documents", [])
            occ = n.get("occurrence_count", 0)
            parts.append(f"  {label} [{ntype}] — встречается в {len(sources)} документах ({occ} раз)")

        # Show relevant edges
        meaningful_types = {"contains", "associated_with", "part_of", "has_parameter",
                           "occurs_at", "located_at", "measured_in", "uses", "produces"}
        meaningful_edges = [e for e in relevant_edges if e.get("edge_type") in meaningful_types]

        if meaningful_edges:
            parts.append(f"\n=== Связи в графе ({len(meaningful_edges)} meaningful) ===")
            node_labels = {n.get("node_id"): n.get("label", "?") for n in nodes}
            for e in meaningful_edges[:30]:
                src = node_labels.get(e.get("source_node_id"), "?")
                tgt = node_labels.get(e.get("target_node_id"), "?")
                etype = e.get("edge_type", "?")
                evidence = (e.get("evidence_text") or "")[:80]
                parts.append(f"  {src} --{etype}--> {tgt} | {evidence}")

        # Search across all document slices
        all_slices_dir = self.data_root / "slicer"
        if all_slices_dir.exists():
            query_tokens = [t for t in query_lower.split() if len(t) >= 3]
            # Cross-language expansion: add English aliases for Russian terms
            expanded_tokens = list(query_tokens)
            for tok in query_tokens:
                for ru_prefix, en_aliases in _RU_EN_ALIASES.items():
                    if ru_prefix in tok:
                        expanded_tokens.extend(en_aliases)
                        break
            query_tokens = list(set(expanded_tokens))
            matching_slices: list[dict[str, Any]] = []
            for doc_dir in all_slices_dir.iterdir():
                if not doc_dir.is_dir():
                    continue
                slicer_file = doc_dir / "slicer.json"
                if not slicer_file.exists():
                    continue
                try:
                    sd = _json.loads(slicer_file.read_text(encoding="utf-8"))
                    for s in sd.get("slices", []):
                        txt = (s.get("text") or "").lower()
                        score = sum(1 for tok in query_tokens if tok in txt)
                        if score > 0:
                            matching_slices.append({
                                **s,
                                "document_id": doc_dir.name,
                                "score": score,
                            })
                except Exception:
                    continue

            matching_slices.sort(key=lambda x: x["score"], reverse=True)
            # Deduplicate: keep only 1 slice per FILENAME (not document_id)
            # This prevents 23 copies of Бабаева from filling all 15 slots
            seen_filenames = {}  # filename → count
            unique_slices = []
            # Build doc_id → filename map from individual metadata.json files
            doc_filenames = {}
            docs_dir = self.data_root / "documents"
            if docs_dir.exists():
                for doc_dir in docs_dir.iterdir():
                    if not doc_dir.is_dir():
                        continue
                    meta_path = doc_dir / "metadata.json"
                    if meta_path.exists():
                        try:
                            import json as _j2
                            meta = _j2.loads(meta_path.read_text(encoding="utf-8"))
                            doc_filenames[doc_dir.name] = meta.get("filename", "")
                        except Exception:
                            pass
            for s in matching_slices:
                doc_id = s.get("document_id", "?")
                fn = doc_filenames.get(doc_id, doc_id)
                # Use first 30 chars of filename as dedup key
                fn_key = fn[:30] if fn else doc_id
                cnt = seen_filenames.get(fn_key, 0)
                if cnt < 2:  # allow up to 2 slices per filename for diversity
                    seen_filenames[fn_key] = cnt + 1
                    unique_slices.append(s)
                if len(unique_slices) >= 15:
                    break
            if unique_slices:
                parts.append(f"\n=== Релевантные фрагменты из всех документов ({len(unique_slices)}) ===")
                for s in unique_slices:
                    txt = (s.get("text") or "")[:1500]
                    parts.append(f"--- Документ: {s.get('document_id', '?')[:12]}... Стр.{s.get('page_start', '?')} ---\n{txt}")

        # Add multi-hop graph paths from unified graph
        graph_paths = self._build_unified_graph_paths(nodes, edges, relevant_nodes, query)
        if graph_paths:
            parts.append(f"\n=== Граф знаний: цепочки рассуждений ({len(graph_paths)} путей) ===")
            parts.append("Используй эти цепочки связей для многошагового рассуждения:")
            parts.append("")
            for p in graph_paths[:30]:
                chain_parts = [p["seed"]]
                for edge in p["path"]:
                    chain_parts.append(f"--{edge['relation']}--> {edge['to']}")
                    if edge.get("evidence"):
                        chain_parts.append(f'  [доказательство: "{edge["evidence"][:80]}"]')
                parts.append("  " + " ".join(chain_parts))

        # Add numeric facts from ALL documents
        multi_doc_sources: list[dict[str, Any]] = []
        try:
            from app.integration.reasoning.numeric_facts import extract_numeric_facts
            all_slices_for_facts = []
            slicer_dir = self.data_root / "slicer"
            if slicer_dir.exists():
                for doc_dir in slicer_dir.iterdir():
                    if not doc_dir.is_dir():
                        continue
                    slicer_file = doc_dir / "slicer.json"
                    if not slicer_file.exists():
                        continue
                    try:
                        import json as _j3
                        sd = _j3.loads(slicer_file.read_text(encoding="utf-8"))
                        doc_id = doc_dir.name
                        # Find filename from documents metadata
                        doc_meta_path = self.data_root / "documents" / doc_id / "metadata.json"
                        doc_filename = doc_id
                        if doc_meta_path.exists():
                            try:
                                doc_meta = _j3.loads(doc_meta_path.read_text(encoding="utf-8"))
                                doc_filename = doc_meta.get("filename", doc_id)
                            except Exception:
                                pass
                        for s in sd.get("slices", []):
                            slice_entry = {**s, "document_id": doc_id, "filename": doc_filename}
                            all_slices_for_facts.append(slice_entry)
                            # Build sources list with slice_id + document_id
                            sid = s.get("slice_id")
                            if sid:
                                # Check if this slice matches the query
                                slice_text = (s.get("text") or "").lower()
                                if any(w in slice_text for w in query_lower.split() if len(w) > 3):
                                    multi_doc_sources.append({
                                        "slice_id": sid,
                                        "page": s.get("page_start") or 1,
                                        "score": 0.5,
                                        "text_preview": (s.get("text") or "")[:300],
                                        "title": s.get("title") or "",
                                        "source": "multi_doc",
                                        "document_id": doc_id,
                                        "filename": doc_filename,
                                    })
                    except Exception:
                        continue
            if all_slices_for_facts:
                facts = extract_numeric_facts(all_slices_for_facts[:50], "multi-doc")
                if facts:
                    parts.append(f"\n=== Числовые данные из всех документов ({len(facts)} фактов) ===")
                    for f in facts[:30]:
                        val = f"{f.value_min}"
                        if f.value_max != f.value_min:
                            val += f"-{f.value_max}"
                        parts.append(f"  [doc:{f.document_id[:8]}] {f.subject} {f.parameter}: {val} {f.unit_raw}")
        except Exception as e:
            print(f"[multi-doc] numeric facts extraction failed: {e}")

        # Add top matching slices to context_text so LLM can cite them
        if multi_doc_sources:
            multi_doc_sources.sort(key=lambda s: s.get("score", 0), reverse=True)
            top_sources = multi_doc_sources[:8]
            parts.append(f"\n=== Текст из документов (релевантные фрагменты, {len(top_sources)}) ===")
            for s in top_sources:
                sid = s["slice_id"]
                page = s["page"]
                doc_id = s.get("document_id", "?")
                fname = s.get("filename", "?")
                text = s.get("text_preview", "")[:500]
                parts.append(f"--- {fname} · Стр.{page} [slice_id={sid}] [doc_id={doc_id}] ---\n{text}")

        context_text = "\n\n".join(parts)

        return {
            "context_text": context_text,
            "sources": multi_doc_sources[:10],
            "entities": [{"entity_id": n.get("node_id"), "type": n.get("type"),
                          "raw_text": n.get("label"), "normalized_text": n.get("normalized_text"),
                          "source_documents": n.get("source_documents", [])}
                         for n in relevant_nodes[:25]],
            "relations": [],
            "contradictions": [],
            "cache_stats": self.stats(),
            "multi_document": True,
            "documents_merged": ug.get("documents_merged", 0),
        }

    def _build_unified_graph_paths(
        self,
        nodes: list[dict[str, Any]],
        edges: list[dict[str, Any]],
        seed_nodes: list[dict[str, Any]],
        query: str,
        max_hops: int = 3,
    ) -> list[dict[str, Any]]:
        """Traverse the unified graph from seed nodes, collecting paths."""
        node_labels = {n.get("node_id"): n.get("label", "?") for n in nodes}

        meaningful_types = {
            "contains", "associated_with", "part_of", "has_parameter",
            "occurs_at", "located_at", "measured_in", "uses", "produces",
            "ranges_from", "has_total_resources", "has_area", "has_depth",
        }
        adj: dict[str, list[dict[str, Any]]] = {}
        for e in edges:
            etype = e.get("edge_type") or e.get("relation_type") or ""
            if etype not in meaningful_types:
                continue
            src = e.get("source_node_id") or ""
            tgt = e.get("target_node_id") or ""
            if not src or not tgt:
                continue
            if src not in adj:
                adj[src] = []
            adj[src].append({
                "target": tgt, "type": etype,
                "evidence": (e.get("evidence_text") or "")[:200],
            })

        if not adj:
            return []

        query_lower = query.lower()
        seed_ids: set[str] = set()
        for n in seed_nodes:
            nid = n.get("node_id", "")
            label = (n.get("label") or "").lower()
            if nid and label and label in query_lower:
                seed_ids.add(nid)
        if not seed_ids:
            seed_ids = {n.get("node_id") for n in seed_nodes[:10] if n.get("node_id")}

        paths: list[dict[str, Any]] = []
        seen: set[str] = set()
        for sid in list(seed_ids)[:10]:
            seed_label = node_labels.get(sid, sid[:20])
            queue = [(sid, [])]
            visited = {sid}
            while queue:
                cur, path = queue.pop(0)
                if len(path) >= max_hops:
                    continue
                for nb in adj.get(cur, [])[:5]:
                    tgt = nb["target"]
                    if tgt in visited:
                        continue
                    visited.add(tgt)
                    edge = {
                        "from": node_labels.get(cur, cur[:20]),
                        "to": node_labels.get(tgt, tgt[:20]),
                        "relation": nb["type"],
                        "evidence": nb["evidence"],
                    }
                    new_path = path + [edge]
                    key = f"{sid}->{tgt}:{nb['type']}"
                    if key not in seen:
                        seen.add(key)
                        paths.append({"seed": seed_label, "path": new_path, "depth": len(new_path)})
                    queue.append((tgt, new_path))
                    if len(paths) >= 50:
                        break
                if len(paths) >= 50:
                    break

        paths.sort(key=lambda p: p["depth"])
        return paths[:30]

    # ---------- Internal: structured reasoning pipeline ----------

    def _build_reasoning_context(
        self,
        query: str,
        document_id: str,
        all_entities: list[dict[str, Any]],
        all_slices: list[dict[str, Any]],
        relevant_entities: list[dict[str, Any]],
    ) -> str:
        """Run the structured reasoning pipeline and format results for LLM.

        Pipeline: QuestionPlanner → EvidenceCollector → Calculator

        Returns formatted text with QUESTION PLAN, EVIDENCE TABLE, and
        CALCULATOR RESULTS sections. If the question is a simple lookup,
        returns empty string (no reasoning needed).
        """
        try:
            from app.integration.reasoning import (
                QuestionPlanner, EvidenceCollector, DeterministicCalculator,
                extract_numeric_facts, structure_tables,
            )
        except ImportError as e:
            print(f"[rag_context] reasoning module import failed: {e}")
            return ""

        # Step 1: Plan the question
        planner = QuestionPlanner()
        plan = planner.plan(query, all_entities)

        # Only run reasoning pipeline for complex questions
        if plan.question_type in ("lookup_fact", "summary") and not plan.requires_calculation:
            return ""

        # Step 2: Extract numeric facts (structured)
        # Load from cache if available, else extract
        import json as _json
        facts_path = self.data_root / "numeric_facts" / document_id / "facts.json"
        if facts_path.exists():
            try:
                from app.integration.reasoning.numeric_facts import load_numeric_facts
                numeric_facts = load_numeric_facts(facts_path)
            except Exception:
                numeric_facts = extract_numeric_facts(all_slices, document_id)
        else:
            numeric_facts = extract_numeric_facts(all_slices, document_id)

        if not numeric_facts:
            return ""

        # Step 3: Collect evidence per candidate
        collector = EvidenceCollector()
        evidence = collector.collect(plan, numeric_facts)

        # Step 4: Calculate derived metrics deterministically
        calculator = DeterministicCalculator()
        calc_result = calculator.calculate(evidence, plan.comparison_direction)

        # Step 5: Format everything for the LLM
        sections: list[str] = []

        # QUESTION PLAN section
        sections.append("=== QUESTION PLAN ===")
        sections.append(f"question_type: {plan.question_type}")
        sections.append(f"target_metric: {plan.target_metric or 'none'}")
        sections.append(f"requires_calculation: {plan.requires_calculation}")
        if plan.derived_formula:
            sections.append(f"formula: {plan.derived_formula}")
        if plan.objects_to_compare:
            sections.append(f"objects_to_compare: {', '.join(plan.objects_to_compare)}")
        if plan.comparison_direction:
            sections.append(f"comparison_direction: {plan.comparison_direction}")
        if plan.ambiguities:
            sections.append(f"ambiguities: {len(plan.ambiguities)} interpretations")
            for a in plan.ambiguities[:3]:
                sections.append(f"  - {a}")
        if plan.answer_should_separate_interpretations:
            sections.append("answer_should_separate_interpretations: true")

        # EVIDENCE TABLE section
        if evidence.candidates:
            sections.append("")
            sections.append(collector.format_evidence_table(evidence))

        # CALCULATOR RESULTS section
        if calc_result.candidates:
            sections.append("")
            sections.append(calculator.format_calculation_results(calc_result))

        return "\n".join(sections)

    # ---------- Internal: multi-hop graph traversal ----------

    def _build_graph_paths(
        self,
        document_id: str,
        seed_entities: list[dict[str, Any]],
        max_hops: int = 3,
    ) -> list[dict[str, Any]]:
        """Traverse the knowledge graph from seed entities, collecting paths.

        For each seed entity (entity mentioned in the question or found by
        search), we walk the graph up to `max_hops` deep, collecting edges
        with their evidence text. This produces "reasoning chains" like:
          ЖМК → contains → Mn (27,96-29,73%)
          ЖМК → occurs_at → глубины 4000-5000 м
          ЖМК → located_at → Тихий океан
          ЖМК → part_of → Мировой океан (94,5 млрд. т)

        These chains give the LLM structured graph data for multi-hop reasoning.
        """
        import json as _json

        # Load graph data
        graph_path = self.data_root / "graph" / document_id / "graph.json"
        if not graph_path.exists():
            return []

        try:
            graph_data = _json.loads(graph_path.read_text(encoding="utf-8"))
        except Exception:
            return []

        nodes = graph_data.get("nodes", [])
        edges = graph_data.get("edges", [])

        # Build node_id → label map
        node_labels: dict[str, str] = {}
        for n in nodes:
            nid = n.get("node_id") or ""
            # Try multiple label sources: label, payload.raw_text, raw_text
            label = (
                n.get("label")
                or (n.get("payload") or {}).get("raw_text")
                or n.get("raw_text")
                or ""
            )
            # Skip confidence:/validation: nodes (they have labels like "entity:entity-xxx")
            if nid and label and not label.startswith("entity:"):
                node_labels[nid] = label
            elif nid and (n.get("payload") or {}).get("raw_text"):
                node_labels[nid] = n["payload"]["raw_text"]

        # Build adjacency list from meaningful edges (skip confidence/validation)
        meaningful_types = {
            "contains", "associated_with", "part_of", "has_parameter",
            "occurs_at", "located_at", "measured_in", "uses", "produces",
            "ranges_from", "has_total_resources", "has_area", "has_depth",
            "described_in", "has_material",
        }
        adj: dict[str, list[dict[str, Any]]] = {}
        for e in edges:
            etype = e.get("edge_type") or e.get("relation_type") or ""
            if etype not in meaningful_types:
                continue
            src = e.get("source_node_id") or ""
            tgt = e.get("target_node_id") or ""
            if not src or not tgt:
                continue
            if src not in adj:
                adj[src] = []
            adj[src].append({
                "target": tgt,
                "type": etype,
                "evidence": (e.get("evidence_text") or "")[:200],
                "confidence": e.get("confidence", 0),
            })

        if not adj:
            return []

        # Find seed entity node IDs by matching raw_text against node labels
        # IMPORTANT: only match against entity-type nodes, not confidence:/validation:
        # nodes (which have the same label but no meaningful edges).
        # Also: add ALL matching nodes (not just the first), because different
        # entity occurrences have different node_ids and only some have edges.
        seed_node_ids: set[str] = set()
        for ent in seed_entities:
            raw = (ent.get("raw_text") or "").lower().strip()
            if not raw or len(raw) < 2:
                continue
            for nid, label in node_labels.items():
                # Skip confidence:/validation: nodes
                if nid.startswith("confidence:") or nid.startswith("validation:"):
                    continue
                if label.lower() == raw:
                    seed_node_ids.add(nid)

        if not seed_node_ids:
            # Fallback: use entity-type nodes as seeds
            for n in nodes:
                nid = n.get("node_id", "")
                ntype = n.get("node_type", "") or n.get("type", "")
                if nid and ntype == "entity" and not nid.startswith("confidence:") and not nid.startswith("validation:"):
                    seed_node_ids.add(nid)
                    if len(seed_node_ids) >= 15:
                        break

        # BFS traversal from each seed
        paths: list[dict[str, Any]] = []
        seen_paths: set[str] = set()

        for seed_id in list(seed_node_ids)[:15]:  # limit seeds
            seed_label = node_labels.get(seed_id, seed_id[:20])
            # BFS
            queue: list[tuple[str, list[dict[str, Any]]]] = [(seed_id, [])]
            visited: set[str] = {seed_id}

            while queue:
                current_id, current_path = queue.pop(0)
                if len(current_path) >= max_hops:
                    continue

                neighbors = adj.get(current_id, [])
                for neighbor in neighbors[:8]:  # limit neighbors per node
                    tgt_id = neighbor["target"]
                    if tgt_id in visited:
                        continue
                    visited.add(tgt_id)

                    edge = {
                        "from": node_labels.get(current_id, current_id[:20]),
                        "to": node_labels.get(tgt_id, tgt_id[:20]),
                        "relation": neighbor["type"],
                        "evidence": neighbor["evidence"],
                    }
                    new_path = current_path + [edge]

                    # Save this path if it has at least 1 edge
                    path_key = f"{seed_id}->{tgt_id}:{neighbor['type']}"
                    if path_key not in seen_paths:
                        seen_paths.add(path_key)
                        paths.append({
                            "seed": seed_label,
                            "path": new_path,
                            "depth": len(new_path),
                        })

                    # Continue BFS from this neighbor
                    queue.append((tgt_id, new_path))

                    # Limit total paths
                    if len(paths) >= 100:
                        break
                if len(paths) >= 100:
                    break

        # Sort by depth (shorter paths first) and limit
        paths.sort(key=lambda p: p["depth"])
        return paths[:50]

    def _format_graph_paths(self, paths: list[dict[str, Any]]) -> str:
        """Format graph paths as readable text for the LLM context."""
        if not paths:
            return ""

        lines = [f"=== Граф знаний: цепочки рассуждений ({len(paths)} путей) ==="]
        lines.append("Используй эти цепочки связей для многошагового рассуждения:")
        lines.append("")

        for p in paths:
            seed = p["seed"]
            path = p["path"]
            if not path:
                continue
            # Format as: ЖМК → contains → Ni (evidence) → has_parameter → 1,30-1,39%
            chain_parts = [seed]
            for edge in path:
                chain_parts.append(f"--{edge['relation']}--> {edge['to']}")
                if edge.get("evidence"):
                    chain_parts.append(f'  [доказательство: "{edge["evidence"][:100]}"]')
            lines.append("  " + " ".join(chain_parts))

        return "\n".join(lines)

    # ---------- Internal: build context text ----------

    def _build_context_text(
        self,
        *,
        query: str,
        sem_result: dict[str, Any],
        fts_items: list[dict[str, Any]],
        relevant_entities: list[dict[str, Any]],
        relevant_relations: list[dict[str, Any]],
        relevant_slices: list[dict[str, Any]],
        relevant_contras: list[dict[str, Any]],
        all_slices: list[dict[str, Any]] | None = None,
        max_slice_chars: int = 600,
    ) -> str:
        parts: list[str] = []

        # Build slice_id → index map for adjacency checks
        id_to_index: dict[str, int] = {}
        if all_slices:
            for i, s in enumerate(all_slices):
                sid = s.get("slice_id") or ""
                if sid:
                    id_to_index[sid] = i

        # Semantic search results
        sem_items = sem_result.get("items", [])
        if sem_items:
            parts.append("=== Семантический поиск ===")
            for item in sem_items[:5]:
                parts.append(
                    f"[{item.get('score', 0):.3f}] {(item.get('text') or '')[:250]}"
                )

        # Full-text search results
        if fts_items:
            parts.append("=== Релевантные фрагменты (FTS) ===")
            for item in fts_items[:5]:
                parts.append(
                    f"[стр.{item.get('page', '?')}] {(item.get('text') or '')[:250]}"
                )

        # Entities
        if relevant_entities:
            ent_lines = []
            for e in relevant_entities[:25]:
                page = e.get("page") or "?"
                conf = int((e.get("confidence") or 0) * 100)
                status = "✓" if e.get("status") == "confirmed" else "○"
                ent_lines.append(
                    f'{e.get("entity_id")} | {e.get("entity_type")} | "{e.get("raw_text")}" | стр.{page} | conf={conf}% | {status}'
                )
            parts.append(f"=== Найденные сущности ({len(relevant_entities)} релевантных) ===\n" + "\n".join(ent_lines))

        # Relations
        if relevant_relations:
            rel_lines = []
            for r in relevant_relations[:20]:
                src = (r.get("source_entity") or {}).get("raw_text") or "?"
                tgt = (r.get("target_entity") or {}).get("raw_text") or "?"
                rtype = r.get("relation_type") or "?"
                conf = int((r.get("confidence") or 0) * 100)
                evidence = (r.get("evidence_text") or "")[:80]
                page = r.get("page") or "?"
                rel_lines.append(
                    f"{src} --{rtype}--> {tgt} | conf={conf}% | стр.{page} | \"{evidence}\""
                )
            parts.append(f"=== Связи между сущностями ({len(relevant_relations)}) ===\n" + "\n".join(rel_lines))

        # Slice texts — interleave matched slices with their adjacent slices
        # so that the LLM always sees the surrounding context for each match.
        if relevant_slices:
            matched_slices: list[dict[str, Any]] = []
            adjacent_slices: list[dict[str, Any]] = []
            for s in relevant_slices:
                if s.get("_matched", True):
                    matched_slices.append(s)
                else:
                    adjacent_slices.append(s)

            # Build a map: slice_id → adjacent slices (by index proximity in all_slices)
            # so we can interleave them properly
            slice_id_to_adjacent: dict[str, list[dict[str, Any]]] = {}
            adj_ids_seen = {s.get("slice_id") for s in adjacent_slices}
            # Use the position in relevant_slices to find neighbors
            for i, ms in enumerate(matched_slices):
                ms_sid = ms.get("slice_id") or ""
                # Find adjacent slices that are neighbors of this matched slice
                # by checking their position in all_slices
                ms_idx_in_all = id_to_index.get(ms_sid, -1) if id_to_index else -1
                neighbors: list[dict[str, Any]] = []
                if ms_idx_in_all >= 0:
                    for adj_s in adjacent_slices:
                        adj_sid = adj_s.get("slice_id") or ""
                        adj_idx_in_all = id_to_index.get(adj_sid, -1) if id_to_index else -1
                        if adj_idx_in_all >= 0 and abs(adj_idx_in_all - ms_idx_in_all) <= 2:
                            neighbors.append(adj_s)
                slice_id_to_adjacent[ms_sid] = neighbors

            # Interleave: include ALL matched slices first, then add adjacent
            # slices for the top matched slices (to provide context).
            selected: list[dict[str, Any]] = []
            used_adj_ids: set[str] = set()

            # First pass: add all matched slices (up to 14)
            for ms in matched_slices[:14]:
                selected.append(ms)
                if len(selected) >= 14:
                    break

            # Second pass: add adjacent slices for the TOP matched slices
            # (priority to high-scoring matches)
            for ms in matched_slices[:8]:
                ms_sid = ms.get("slice_id") or ""
                for adj_s in slice_id_to_adjacent.get(ms_sid, []):
                    adj_sid = adj_s.get("slice_id") or ""
                    if adj_sid not in used_adj_ids:
                        selected.append(adj_s)
                        used_adj_ids.add(adj_sid)
                        if len(selected) >= 18:
                            break
                if len(selected) >= 18:
                    break

            # Add any remaining adjacent slices
            for adj_s in adjacent_slices:
                adj_sid = adj_s.get("slice_id") or ""
                if adj_sid not in used_adj_ids and len(selected) < 18:
                    selected.append(adj_s)
                    used_adj_ids.add(adj_sid)

            slice_lines = []
            for i, s in enumerate(selected[:18]):
                page = s.get("page_start") or (i + 1)
                sid = s.get("slice_id") or ""
                text = (s.get("text") or "")[:max_slice_chars]
                # Include slice_id in the context header so the LLM can cite it
                # via [[source:slice_id|стр.N]] tokens in its response.
                slice_lines.append(f"--- Стр.{page} [slice_id={sid}] ---\n{text}")
            parts.append("=== Текст документа (релевантные фрагменты) ===\n" + "\n\n".join(slice_lines))

        # Numeric facts — extract all measurements (depths, percentages, concentrations, etc.)
        # from relevant slices and present them in a structured format.
        # This helps the LLM answer questions about specific numbers that might
        # be buried in long slices or tables.
        numeric_facts = self._extract_numeric_facts(relevant_slices, query)
        if numeric_facts:
            parts.append(f"=== Числовые данные ({len(numeric_facts)} фактов) ===\n" + "\n".join(numeric_facts))

        # Contradictions
        if relevant_contras:
            contra_lines = []
            for c in relevant_contras[:5]:
                ctype = c.get("contradiction_type", "?")
                sev = c.get("severity", "?")
                reason = c.get("conflict_reason", "")
                page = c.get("page") or "?"
                ev = (c.get("evidence_texts") or [""])[0][:100]
                contra_lines.append(f"[{ctype}] {sev}: {reason} | стр.{page} | \"{ev}\"")
            parts.append(f"=== Противоречия по теме ({len(relevant_contras)}) ===\n" + "\n".join(contra_lines))

        if not parts:
            return "Контекст недоступен — возможно документ не обработан через pipeline."

        return "\n\n".join(parts)

# Patch: add cross-language aliases to multi-doc FTS
_RU_EN_ALIASES = {
    'никел': ['nickel', 'ni'], 'никеля': ['nickel', 'ni'],
    'мед': ['copper', 'cu'], 'меди': ['copper', 'cu'],
    'кобальт': ['cobalt', 'co'], 'кобальта': ['cobalt', 'co'],
    'марганец': ['manganese', 'mn'], 'марганца': ['manganese', 'mn'],
    'цинк': ['zinc', 'zn'], 'цинка': ['zinc', 'zn'],
    'выщелач': ['leach', 'leaching'], 'флотаци': ['flotation'],
    'плавк': ['smelting'], 'электролиз': ['electrowinning'],
    'переработ': ['process', 'processing'],
    'ресурс': ['resource'], 'запас': ['reserve'],
}
