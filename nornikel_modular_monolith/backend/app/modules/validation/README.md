# Validation Module

Standalone preliminary validation module for the modular monolith.

## Purpose

`validation` receives entities, relations, confidence scores, slices, and normalized terms and returns a preliminary decision for each item.

It does not confirm facts permanently and never sets `green` or `verified`. Final confirmation is reserved for `expert_review`.

## Statuses

- `candidate`
- `needs_review`
- `weak_evidence`
- `missing_evidence`
- `conflict_suspected`
- `auto_supported`

## Endpoints

- `GET /api/v1/validation/health`
- `GET /api/v1/validation/status`
- `GET /api/v1/validation/mock`
- `POST /api/v1/validation/run`
- `POST /api/v1/validation/validate`
- `POST /api/v1/validation/validate-entities`
- `POST /api/v1/validation/validate-relations`
- `GET /api/v1/validation/documents/{document_id}`
- `GET /api/v1/validation/slices/{slice_id}`

## Notes

- Uses local JSON storage only.
- Keeps mock fallback.
- Remains standalone and easy to transfer to the integrator.
