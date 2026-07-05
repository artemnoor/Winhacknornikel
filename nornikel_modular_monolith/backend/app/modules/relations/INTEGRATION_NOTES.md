# Relations Integration Notes

## Purpose

This module extracts candidate relations from:

- entities
- slices
- normalized terms

## Integration contract

- Keep the module as a standalone folder.
- Do not embed it into the monolith yet.
- Preserve the current endpoints.
- Do not change shared DTOs without a separate stop.

## Output shape

Each relation includes:

- `relation_id`
- `relation_type`
- `source_entity`
- `target_entity`
- `confidence`
- `confidence_reason`
- `extraction_method`
- `status`
- provenance fields

## Notes for the next module

- All relations remain `candidate` by default.
- Confidence should be used as input for later ranking/validation.
- The output already contains `relation_keys` and per-slice/per-page grouping hints.

