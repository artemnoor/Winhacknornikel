# Entities Integration Notes

## Purpose

This module extracts structured entities from:

- raw text
- parsed documents via slices
- normalized terms produced by `term_normalization`

## Integration contract

- Keep the module as a standalone folder.
- Do not merge its persistence format into the monolith directly.
- Preserve the current endpoints.
- Do not change shared DTOs without an explicit stop.

## Key outputs

- `EntityItem` records with provenance
- `EntityDocumentRecord` for whole-document retrieval
- `EntitySliceRecord` for slice retrieval

## Future relation-friendly fields

Each entity already carries:

- `source_document_id`
- `slice_id`
- `page`
- `text_span`
- `start_char`
- `end_char`
- `canonical_id` when available
- `relation_keys`

## Operational notes

- Heavy NLP is optional.
- Dictionary + rule extraction is the default path.
- Unknown or suspicious candidates are returned instead of being dropped.

