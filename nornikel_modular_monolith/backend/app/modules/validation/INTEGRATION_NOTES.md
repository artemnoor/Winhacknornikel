# Validation Integration Notes

## What this module returns

- `validation_status`
- `validation_reason`
- `validation_warnings`
- `required_review`
- `suggested_next_action`

## Inputs

- entities
- relations
- confidence results
- slices
- normalized terms

## Important behavior

- This module is preliminary only.
- It does not mark anything as `green` or `verified`.
- It keeps unknown or weak items instead of dropping them.
- `mock` fallback stays available.

## Integration checklist

- Keep the module folder standalone.
- Do not merge its DTOs into shared contracts without a separate review.
- Wire the module into the monolith only when the integrator is ready.
