# Term Normalization Integration Notes

## What the integrator should do

1. Mount `get_term_normalization_router()` into the main FastAPI app at `/api/v1/term_normalization`.
2. Keep the module isolated from the monolith until the integrator is ready to wire it into the pipeline.
3. Do not change shared DTOs just to feed this module.
4. Preserve the base endpoints exactly as implemented here.

## Data model

- Input can be raw text, a list of terms, or slicer-style slices.
- Output always preserves unknown terms instead of dropping them.
- Confidence includes a human-readable reason via `confidence_reason`.

## Dictionary extension

- Built-in dictionaries live in `backend/app/modules/term_normalization/data/`
- Additional dictionaries can be dropped into `TERM_NORMALIZATION_DICTIONARIES_DIR`
- Supported file formats are JSON and YAML

## Matching rules

- `strict` mode uses exact and lemma-based matching only
- `balanced` is the default and allows conservative fuzzy fallback
- `fuzzy` lowers the threshold but still avoids very loose matches

## Compatibility notes

- This module does not require any main-monolith integration yet
- Unknown terms are returned with `status=unknown`
- The repository is in-memory and file-backed for dictionaries only; it does not persist runtime normalization results
