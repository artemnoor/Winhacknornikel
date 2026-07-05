"""RAG Gap Checker module.

Compares RAG/semantic_search results against the knowledge graph.
If RAG finds a relevant fragment but the graph has no corresponding
entity/relation/fact, a candidate is created (NOT confirmed).

Candidates flow: rag_gap_checker → confidence → validation → expert_review.

Rules:
  - Never sets green/verified/human_approved.
  - All candidates have status="candidate".
  - Provenance is preserved (document_id, slice_id, page, evidence_text).
  - Score calibration: high (≥0.5), medium (0.3-0.5), weak (<0.3).
  - Weak matches are still created but flagged as "weak_candidate".
"""
