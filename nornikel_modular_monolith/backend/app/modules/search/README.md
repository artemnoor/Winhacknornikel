# Search Module

Standalone full-text search module for the modular monolith.

## What it does

- indexes documents, pages, blocks, slices, entities, relations, claims, and facts
- uses a lightweight Python inverted index
- supports query filters and document-level lookup
- preserves provenance in search results
- keeps a mock fallback for safe execution

## Endpoints

- `GET /api/v1/search/health`
- `GET /api/v1/search/status`
- `GET /api/v1/search/mock`
- `POST /api/v1/search/run`
- `POST /api/v1/search/index`
- `POST /api/v1/search/query`
- `GET /api/v1/search/documents/{document_id}`
- `GET /api/v1/search/stats`

## Filters

- `document_id`
- `result_type`
- `entity_type`
- `status`
- `date_from`
- `date_to`
- `min_score`

## Notes

- semantic search is intentionally not included here
- PostgreSQL FTS / SQLite FTS can be added later as optional backends
