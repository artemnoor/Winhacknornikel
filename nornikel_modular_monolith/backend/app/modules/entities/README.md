# Entities Module

Standalone real-module for entity extraction in the "Научный клубок" modular monolith.

## What it does

- Extracts entities from raw text or slicer outputs.
- Uses a hybrid approach:
  - built-in dictionaries for domain entities;
  - rule-based candidates for identifiers, measurements, claims and results;
  - optional NLP backend when available.
- Preserves provenance for every entity:
  - `source_document_id`
  - `slice_id`
  - `page`
  - `text_span`
  - `start_char`
  - `end_char`

## Inputs

- Raw text
- Slicer slices
- Normalized terms from `term_normalization`
- Optional document and artifact identifiers

## Outputs

- Document-level entity collections
- Slice-level entity collections
- Persistent JSON records under the local cache directory

## Endpoints

- `GET /api/v1/entities/health`
- `GET /api/v1/entities/status`
- `GET /api/v1/entities/mock`
- `POST /api/v1/entities/run`
- `POST /api/v1/entities/extract-from-text`
- `POST /api/v1/entities/extract-from-slices`
- `GET /api/v1/entities/documents/{document_id}`
- `GET /api/v1/entities/slices/{slice_id}`

## Dependencies

- `fastapi`
- `pydantic`
- `pytest`
- `rapidfuzz`
- `pymorphy3`
- optional: `spacy`, `gliner`

## Notes

- The module is intentionally standalone.
- It does not need integration into the main monolith yet.
- Mock fallback is preserved for manual and integration safety.

