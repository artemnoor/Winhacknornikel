# Documents Integration Notes

## What the integrator should do

1. Mount `get_documents_router()` into the main FastAPI app at `/api/v1/documents`.
2. Preserve the base endpoints exactly as implemented here.
3. Reuse `DocumentsSettings`, `DocumentService`, and `DocumentRepository` as the current embeddable module boundary.
4. If a shared storage or database layer becomes available later, replace only `DocumentRepository` and keep the router/service contracts unchanged.

## Current limitations

- persistence is local filesystem based
- the module is intentionally self-contained so it can be handed off before central storage exists

## Compatibility notes

- `run` still supports a mock fallback
- upload returns structured module envelopes instead of raw payloads
- no shared DTOs are required outside this module yet

