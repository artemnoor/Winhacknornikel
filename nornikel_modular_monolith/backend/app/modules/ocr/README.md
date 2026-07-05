# OCR Module

`ocr` is the real OCR module for the modular monolith. It can process standalone images, storage-backed artifacts, parser-style page inputs, and PDF pages rendered on the fly.

## What it does

- OCRs images, scanned pages, and PDF pages
- resolves inputs from `source_path`, `document_id`, and `artifact_id`
- supports parser-style page/image inputs through `pages`
- preserves base endpoints:
  - `GET /api/v1/ocr/health`
  - `GET /api/v1/ocr/status`
  - `GET /api/v1/ocr/mock`
  - `POST /api/v1/ocr/run`
- adds real OCR endpoints:
  - `POST /api/v1/ocr/run-page`
  - `POST /api/v1/ocr/run-document`
  - `GET /api/v1/ocr/documents/{document_id}/ocr-blocks`

## Runtime behavior

- `OCR_BACKEND=paddle|tesseract|auto|mock` controls backend selection, and defaults to `auto`
- `USE_REAL_OCR=1` keeps the module on the real path when a real backend is available
- `OCR_CACHE_DIR` changes the local cache root
- `OCR_SOURCE_DIRS`, `STORAGE_STORAGE_DIR`, `DOCUMENTS_STORAGE_DIR`, and `PARSER_CACHE_DIR` help it resolve inputs from neighboring modules
- `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True` is set automatically before PaddleOCR initialization to keep offline and CI runs fallback-friendly
- `run` falls back to `tesseract` or the mock response when a source cannot be handled by PaddleOCR

## Key files

- `app.py` - standalone FastAPI app factory for tests and embedding
- `router.py` - API routes
- `service.py` - OCR workflow
- `adapters.py` - image loading, preprocessing, and backend adapters
- `repository.py` - local OCR result cache
- `schemas.py` - request/response DTOs

## Install PaddleOCR

The official PaddleOCR docs recommend installing PaddlePaddle first, then PaddleOCR itself.

```bash
# Example CPU setup - follow the official PaddlePaddle wheel selector for your platform
pip install paddlepaddle
pip install paddleocr

# Or install the full package with extra features
pip install "paddleocr[all]"
```

Useful official references:
- [PaddleOCR repository](https://github.com/PaddlePaddle/PaddleOCR)
- [PaddleOCR quick start and installation docs](https://github.com/PaddlePaddle/PaddleOCR/blob/main/docs/version3.x/pipeline_usage/OCR.en.md)
- [PP-OCRv5 multilingual recognition docs](https://github.com/PaddlePaddle/PaddleOCR/blob/main/docs/version3.x/algorithm/PP-OCRv5/PP-OCRv5_multi_languages.en.md)

## Backend selection

- `OCR_BACKEND=paddle` uses PaddleOCR / PP-OCRv5 first, then falls back to Tesseract if Paddle fails.
- `OCR_BACKEND=tesseract` forces Tesseract.
- `OCR_BACKEND=auto` tries PaddleOCR first, then Tesseract, then mock if both fail.
- `OCR_BACKEND=mock` skips OCR and returns the mock response.

Optional language tuning:

```bash
OCR_LANG=en
OCR_VERSION=PP-OCRv5
```

## Example run

```bash
export OCR_BACKEND=auto
export OCR_CACHE_DIR=/tmp/nornikel-ocr-cache
python -m uvicorn backend.app.modules.ocr.app:create_ocr_app --factory
```

Example request:

```bash
curl -X POST http://localhost:8000/api/v1/ocr/run-document \
  -H "Content-Type: application/json" \
  -d '{"source_path":"C:/data/sample.png","request_id":"req-1"}'
```

Example response fragment:

```json
{
  "status": "real",
  "module": "ocr",
  "data": {
    "ocr_backend": "paddleocr",
    "page_count": 1,
    "pages": [
      {
        "page_number": 1,
        "text": "HELLO OCR"
      }
    ]
  }
}
```

Surya is intentionally not wired in here. It remains a future optional backend if we need a heavier multimodal OCR path later.

## Testing

```bash
pytest tests/modules/ocr -v
```

## Integration notes

See `INTEGRATION_NOTES.md` for the handoff checklist for the integrator agent.
