# Storage Integration Notes

## What the integrator should do

1. Mount `get_storage_router()` into the main FastAPI app at `/api/v1/storage`.
2. Preserve the base endpoints exactly as implemented here.
3. Reuse `StorageSettings`, `StorageService`, and `StorageRepository` as the current embeddable module boundary.
4. Replace only `StorageRepository` later if the project adopts MinIO or another object store.

## Current limitations

- persistence is local filesystem based
- the module is intentionally self-contained so it can be handed off before central storage exists

## Compatibility notes

- `run` still supports a mock fallback
- upload returns structured module envelopes instead of raw payloads
- no shared DTOs are required outside this module yet

