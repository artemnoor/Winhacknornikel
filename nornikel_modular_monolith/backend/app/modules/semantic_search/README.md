# Semantic Search Module

Standalone semantic search module for the modular monolith.

## What it does

- indexes the same content families as full-text search
- uses `sentence-transformers` when available
- falls back to lexical similarity when embeddings are unavailable
- keeps a local in-memory / file-backed vector index
- caches embeddings to avoid recomputation

## Endpoints

- `GET /api/v1/semantic_search/health`
- `GET /api/v1/semantic_search/status`
- `GET /api/v1/semantic_search/mock`
- `POST /api/v1/semantic_search/run`
- `POST /api/v1/semantic_search/index`
- `POST /api/v1/semantic_search/query`
- `POST /api/v1/semantic_search/similar`
- `GET /api/v1/semantic_search/documents/{document_id}`
- `GET /api/v1/semantic_search/stats`

## Notes

- default model: `paraphrase-multilingual-MiniLM-L12-v2`
- multilingual RU/EN support is expected via the embedding model
- Qdrant / OpenSearch are future optional adapters, not required now
