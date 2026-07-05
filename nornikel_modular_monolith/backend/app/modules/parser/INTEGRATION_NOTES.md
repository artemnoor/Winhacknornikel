# Parser Integration Notes

## What the integrator should do

1. Mount `get_parser_router()` into the main FastAPI app at `/api/v1/parser`.
2. Preserve the base endpoints exactly as implemented here.
3. Reuse `ParserSettings`, `ParserService`, and `ParserRepository` as the current embeddable module boundary.
4. Keep source resolution compatible with storage-style layouts so the module can consume `document_id`, `artifact_id`, or local file paths without import-time coupling to other modules.
5. Keep the collection endpoints paginated and do not reintroduce the old monolithic parsed payload into `parse-document`.

## Source resolution order

1. Explicit `source_path`
2. `document_id` under the configured source roots
3. `artifact_id` under the configured source roots

## Current cache layout

- `summary.json` and `parsed.json` store the compact parser summary
- `pages.jsonl`, `blocks.jsonl`, `tables.jsonl`, and `images.jsonl` store the detailed collections
- cached results expose `cache_paths` and `result_ids` so the integrator can link collections without coupling to internal storage details

## Current limitations

- PDF table extraction is intentionally capped by `PARSER_TABLE_TIMEOUT_SECONDS`
- parsing falls back to a text-based path when optional libraries are unavailable
- the module is intentionally self-contained so it can be handed off before central integration exists

## Compatibility notes

- `run` still supports a mock fallback
- `status()` returns only summary/index information
- sliced and downstream consumers should read collection endpoints or collection files instead of assuming `parse-document` returns the full parsed payload
