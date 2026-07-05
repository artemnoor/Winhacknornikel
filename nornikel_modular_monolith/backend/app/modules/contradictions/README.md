# Contradictions Module

Standalone contradiction detection module for the modular monolith.

## Purpose

`contradictions` scans entities, relations, confidence results, validation results, slices, and normalized terms for possible conflicts.

It does not remove facts, does not select the “correct” version, and does not resolve conflicts automatically.

## Conflict status

- `conflict_candidate`
- `needs_expert_review`
- `resolved`
- `dismissed`

Default status: `conflict_candidate`

## Conflict types

- `numeric_mismatch`
- `unit_mismatch`
- `opposite_claim`
- `different_condition`
- `different_result`
- `source_disagreement`
- `duplicate_conflict`

## Endpoints

- `GET /api/v1/contradictions/health`
- `GET /api/v1/contradictions/status`
- `GET /api/v1/contradictions/mock`
- `POST /api/v1/contradictions/run`
- `POST /api/v1/contradictions/detect`
- `GET /api/v1/contradictions/documents/{document_id}`
- `GET /api/v1/contradictions/slices/{slice_id}`
- `GET /api/v1/contradictions/{contradiction_id}`

## Notes

- Keeps all conflicting facts.
- Uses local JSON storage only.
- Maintains mock fallback.
