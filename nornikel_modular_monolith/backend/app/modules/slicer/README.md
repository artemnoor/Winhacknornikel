# Slicer Module

`slicer` is the semantic slicing module for the modular monolith. It consumes parser/OCR outputs, groups them into meaningful slices, and keeps the module self-contained for later integration.

## What it does

- consumes `blocks`, `ocr_blocks`, `pages`, `tables`, `images`, `entities`, and `relations`
- builds rule-based semantic slices from headings, tables, lists, and OCR blocks
- preserves the required base endpoints:
  - `GET /api/v1/slicer/health`
  - `GET /api/v1/slicer/status`
  - `GET /api/v1/slicer/mock`
  - `POST /api/v1/slicer/run`
- adds real slicing endpoints:
  - `POST /api/v1/slicer/slice-document`
  - `GET /api/v1/slicer/documents/{document_id}/slices`
  - `GET /api/v1/slicer/slices/{slice_id}`

## Runtime behavior

- `USE_REAL_SLICER=1` enables the real path reported by `status`
- `SLICER_CACHE_DIR` changes the local slice cache root
- `SLICER_PARSER_DIRS` and `SLICER_OCR_DIRS` let the module read cached parser/OCR results by `document_id` or `artifact_id`
- `SLICER_USE_MOCK_AI=1` enables the heuristic fallback used for ambiguous layouts
- `run` falls back to the mock response when no usable input blocks can be resolved and fallback is allowed

## Key files

- `app.py` - standalone FastAPI app factory for tests and embedding
- `router.py` - API routes
- `service.py` - slicing workflow
- `adapters.py` - source loading and rule-based slicing helpers
- `repository.py` - local slice cache
- `schemas.py` - request/response DTOs

## Optimization notes

This version includes the production hardening pass:

- parser/OCR block defaults are preserved correctly during normalization
- `max_chars_per_slice` is enforced for normal text flow and oversized text blocks are split safely
- custom `SlicerOptions` are passed through title/type/confidence helpers instead of creating hidden defaults
- local cache paths are encoded as safe single path components to prevent path traversal
- `slice_id -> document_id` lookup index speeds up single-slice reads
- generated `__pycache__` and `.pyc` files are excluded from the package

## Testing

```bash
pytest tests/modules/slicer -v
```

## Integration notes

See `INTEGRATION_NOTES.md` for the handoff checklist for the integrator agent.
