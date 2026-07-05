# Relations Module

Standalone candidate relation extraction module for the "Научный клубок" modular monolith.

## What it does

- Builds candidate relations from entities, slices, and normalized terms.
- Uses a rule/proximity-first strategy.
- Keeps all outputs in `candidate` status by default.
- Preserves provenance for every relation:
  - `source_document_id`
  - `slice_id`
  - `page`
  - `source_entity_id`
  - `target_entity_id`
  - `evidence_text`
  - `text_span`

## Supported relation types

- `uses_material`
- `operates_at_condition`
- `produces_output`
- `described_in`
- `validated_by`
- `contradicts`
- `has_parameter`
- `has_property`
- `performed_at`
- `authored_by`

## Endpoints

- `GET /api/v1/relations/health`
- `GET /api/v1/relations/status`
- `GET /api/v1/relations/mock`
- `POST /api/v1/relations/run`
- `POST /api/v1/relations/extract-from-data`
- `POST /api/v1/relations/extract-from-slices`
- `GET /api/v1/relations/documents/{document_id}`
- `GET /api/v1/relations/slices/{slice_id}`

## Dependencies

- `fastapi`
- `pydantic`
- `pytest`
- `rapidfuzz`
- optional: `PyYAML`

## Notes

- This module is intentionally standalone.
- It does not promote relations to confirmed status.
- `expert_review` will do the final validation step later.

