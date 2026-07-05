# Contradictions Integration Notes

## What this module returns

- `contradiction_id`
- `contradiction_type`
- `severity`
- `confidence`
- `conflict_reason`
- `required_review`
- `suggested_next_action`

## Important behavior

- Conflicts are candidates only.
- No automatic resolution is performed.
- Conflicting facts must be preserved by the integrator.
- `resolution` is present but intentionally empty.

## Lookup endpoints

- by `document_id`
- by `slice_id`
- by `contradiction_id`

## Integration checklist

- Keep the module standalone.
- Do not alter shared DTOs without a separate review.
- Wire it into the monolith only when the integrator is ready.
