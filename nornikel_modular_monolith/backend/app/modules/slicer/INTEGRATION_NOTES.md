# Slicer Integration Notes

## What the integrator should do

1. Mount `get_slicer_router()` into the main FastAPI app at `/api/v1/slicer`.
2. Preserve the base endpoints exactly as implemented here.
3. Reuse `SlicerSettings`, `SlicerService`, and `SlicerRepository` as the current embeddable module boundary.
4. Keep parser/OCR compatibility by passing through `document_id`, `artifact_id`, `source_path`, and block payloads without reworking shared DTOs.

## Input compatibility

1. Direct `blocks` payloads from parser or upstream services.
2. `ocr_blocks` when OCR is run separately.
3. Cached parser results from `PARSER_CACHE_DIR`-style folders.
4. Cached OCR results from `OCR_CACHE_DIR`-style folders.

## Current limitations

- slicing is intentionally rule-based first
- the mock AI fallback is a heuristic placeholder, not a real LLM integration
- persistence is local filesystem based

## Compatibility notes

- `run` still supports a mock fallback
- slices are cached locally for later lookup by `document_id` and `slice_id`
- no shared DTO changes are required outside this module yet

## Hardening included

- Filesystem cache keys are URL-encoded before path creation. API-level document IDs remain unchanged.
- `slice_index.json` is created in the cache root and can be regenerated automatically if stale.
- Long text blocks may be split into `block_id#part-N` blocks with `split_from_block_id` metadata.
