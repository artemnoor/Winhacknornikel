# Confidence Module

Standalone confidence scoring module for the "Научный клубок" modular monolith.

## What it does

- Scores entities and relations on a `0-100` scale.
- Explains each score with:
  - `confidence`
  - `confidence_level`
  - `confidence_reason`
  - `score_breakdown`
- Keeps statuses conservative:
  - no `verified`
  - no `green`
  - default `candidate`

## Inputs

- Entities
- Relations
- Slices
- Normalized terms

## Outputs

- Entity confidence scores
- Relation confidence scores
- Document-level summary
- Slice-level retrieval

## Endpoints

- `GET /api/v1/confidence/health`
- `GET /api/v1/confidence/status`
- `GET /api/v1/confidence/mock`
- `POST /api/v1/confidence/run`
- `POST /api/v1/confidence/evaluate`
- `POST /api/v1/confidence/evaluate-entities`
- `POST /api/v1/confidence/evaluate-relations`
- `GET /api/v1/confidence/documents/{document_id}`
- `GET /api/v1/confidence/slices/{slice_id}`

## Dependencies

- `fastapi`
- `pydantic`
- `pytest`

## Notes

- This module is standalone.
- It is designed to be used before validation and expert review.
- The formulas are intentionally transparent and easy to tune later.

