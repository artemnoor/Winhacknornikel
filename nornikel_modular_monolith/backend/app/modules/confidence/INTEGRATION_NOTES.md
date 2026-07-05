# Confidence Integration Notes

## Purpose

This module estimates confidence for:

- entities
- relations

using provenance, canonical matches, extraction method, text quality, proximity, and numeric/unit cues.

## Integration contract

- Keep the module standalone.
- Do not change shared DTOs without an explicit stop.
- Preserve the current endpoints.

## Output contract

Every scored item includes:

- `confidence`
- `confidence_level`
- `confidence_reason`
- `score_breakdown`

## Behavioral rules

- Confidence is numeric on a `0-100` scale.
- Status remains conservative.
- No `verified` or `green` status is produced here.

