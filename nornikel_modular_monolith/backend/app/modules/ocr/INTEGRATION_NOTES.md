# OCR Integration Notes

## What the integrator should do

1. Mount `get_ocr_router()` into the main FastAPI app at `/api/v1/ocr`.
2. Preserve the base endpoints exactly as implemented here.
3. Reuse `OcrSettings`, `OcrService`, and `OcrRepository` as the current embeddable module boundary.
4. Keep source resolution compatible with storage-style layouts and parser cache layouts so the module can consume `source_path`, `document_id`, or `artifact_id` without import-time coupling to other modules.
5. Preserve `OCR_BACKEND=paddle|tesseract|auto|mock` as the main runtime switch.

## Source resolution order

1. Explicit `source_path`
2. `document_id` under the configured source roots
3. `artifact_id` under the configured source roots
4. Direct `pages` inputs with base64 or image paths

## Backend order

- `paddle` -> `tesseract` fallback
- `tesseract` -> mock fallback if Tesseract is unavailable
- `auto` -> PaddleOCR first, then Tesseract, then mock
- `mock` -> mock only

## Current limitations

- optional OCR backends are used only when available and enabled
- PaddleOCR is initialized with offline-friendly model-source checks disabled to avoid CI/network failures
- the module is intentionally self-contained so it can be handed off before central integration exists

## Compatibility notes

- `run` still supports a mock fallback
- OCR results are cached locally for later block lookup
- no shared DTOs are required outside this module yet
