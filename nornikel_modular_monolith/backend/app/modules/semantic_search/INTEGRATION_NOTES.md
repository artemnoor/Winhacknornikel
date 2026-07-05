# Semantic Search Integration Notes

## Behavior

- standalone semantic query layer
- optional sentence-transformers backend with lexical fallback
- local vector cache and embedding cache are file-backed
- API responses do not expose raw embeddings

## Integration

- wire only after the upstream document / graph / search data flow is stable
- keep shared DTOs unchanged unless a separate stop is approved
- optional future adapters: Qdrant, OpenSearch, other vector backends
