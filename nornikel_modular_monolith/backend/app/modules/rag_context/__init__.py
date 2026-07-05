"""RAG Context module — unified single-call RAG context provider.

Problem this module solves:
  /api/chat (Next.js route) used to make 6 separate HTTP calls to the backend
  per chat message:
    1. POST /api/v1/semantic_search/yandex-search
    2. POST /api/v1/search/query
    3. GET  /api/v1/entities/documents/{id}            (returns ALL entities)
    4. GET  /api/v1/relations/documents/{id}           (returns ALL relations)
    5. GET  /api/v1/slicer/documents/{id}/slices       (returns ALL slices)
    6. GET  /api/v1/contradictions/documents/{id}      (returns ALL contradictions)

  On a 4GB RAM box, this killed the backend after 2-3 chat messages because:
    - Each call re-spawns a curl subprocess (Next.js execSync).
    - Each call returns a huge JSON payload (all entities/relations/slices).
    - The semantic_search call re-embeds ALL slices on every query (cached on disk
      but each request still iterates all of them).

Solution:
  This module exposes ONE endpoint: `POST /api/v1/rag_context/build`.

  It accepts `{query, document_id, top_k, history}` and returns:
    {
      "context_text": "<pre-built RAG context for the LLM>",
      "sources":     [{slice_id, page, score, text_preview}, ...],
      "entities":    [{entity_id, type, raw_text, page, confidence}, ...],  # filtered
      "relations":   [{source, target, type, evidence}, ...],                # filtered
      "contradictions": [{type, severity, reason, page, evidence}, ...],     # filtered
      "cache_stats": {...}
    }

  Internally it uses per-document_id TTL caches (10 min) so the second chat
  message about the same document is essentially free.
"""
from .router import get_rag_context_router

__all__ = ["get_rag_context_router"]
