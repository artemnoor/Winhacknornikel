# Documents Module

`documents` is the first real module in the modular monolith. It provides document upload, metadata persistence, document lookup, list/status endpoints, and the required base mock/fallback surfaces.

## What it does

- accepts uploads via `POST /api/v1/documents/upload`
- stores document bytes and metadata locally
- exposes lookup and status endpoints
- preserves base endpoints:
  - `GET /api/v1/documents/health`
  - `GET /api/v1/documents/status`
  - `GET /api/v1/documents/mock`
  - `POST /api/v1/documents/run`

## Runtime behavior

- `USE_REAL_DOCUMENTS=1` enables the real path reported by `status`
- `DOCUMENTS_STORAGE_DIR` changes the local storage root
- `run` falls back to the mock response when no document is supplied or lookup fails and fallback is allowed

## Key files

- `app.py` - standalone FastAPI app factory for tests and embedding
- `router.py` - API routes
- `service.py` - document workflow
- `repository.py` - local persistence adapter
- `schemas.py` - request/response DTOs

## Testing

```bash
pytest tests/modules/documents -v
```

## Integration notes

See `INTEGRATION_NOTES.md` for the handoff checklist for the integrator agent.

