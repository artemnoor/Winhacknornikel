# Parser Module

`parser` is the real document parsing module for the modular monolith. It resolves inputs from a local file path, a `document_id`, or an `artifact_id`, then caches a compact summary plus separate page/block/table/image collections for later lookup.

## What it does

- parses PDFs, DOCX, TXT, and XLSX files
- resolves storage-style layouts for `document_id` and `artifact_id`
- keeps the base endpoints:
  - `GET /api/v1/parser/health`
  - `GET /api/v1/parser/status`
  - `GET /api/v1/parser/mock`
  - `POST /api/v1/parser/run`
- adds the real document parsing endpoint:
  - `POST /api/v1/parser/parse-document`
- exposes paginated collection endpoints:
  - `GET /api/v1/parser/documents/{document_id}/pages?limit=...&offset=...`
  - `GET /api/v1/parser/documents/{document_id}/blocks?limit=...&offset=...`
  - `GET /api/v1/parser/documents/{document_id}/tables?limit=...&offset=...`
  - `GET /api/v1/parser/documents/{document_id}/images?limit=...&offset=...`

## Runtime behavior

- `USE_REAL_PARSER=1` enables the real path reported by `status`
- `PARSER_CACHE_DIR` changes the local cache root
- `PARSER_SOURCE_DIRS`, `STORAGE_STORAGE_DIR`, and `DOCUMENTS_STORAGE_DIR` help it resolve storage-backed inputs
- `PARSER_TABLE_TIMEOUT_SECONDS` limits the pdfplumber table pass so large PDFs do not block forever
- `run` falls back to the mock response when no source can be resolved and fallback is allowed

## Cache layout

Each parsed document is stored as a compact summary plus separate JSONL collections:

- `summary.json` and `parsed.json` - lightweight document summary
- `pages.jsonl` - page summaries and references
- `blocks.jsonl` - full text blocks
- `tables.jsonl` - full table records
- `images.jsonl` - image records

The parser response returns cache paths and stable result ids instead of the full parsed payload.

## Key files

- `app.py` - standalone FastAPI app factory for tests and embedding
- `router.py` - API routes
- `service.py` - parsing workflow
- `adapters.py` - format-specific parsing adapters
- `repository.py` - local parsed-result cache
- `schemas.py` - request/response DTOs

## Testing

```bash
pytest tests/modules/parser -v
```

## Integration notes

See `INTEGRATION_NOTES.md` for the handoff checklist for the integrator agent.
