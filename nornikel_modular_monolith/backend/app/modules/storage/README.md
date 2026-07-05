# Storage Module

`storage` is the real artifact storage module for the modular monolith. It persists uploaded files locally, keeps artifact metadata, and exposes lookup and list endpoints while preserving the required base mock surfaces.

## What it does

- accepts uploads via `POST /api/v1/storage/upload`
- stores artifact bytes and metadata locally
- exposes artifact lookup, listing, and download
- preserves base endpoints:
  - `GET /api/v1/storage/health`
  - `GET /api/v1/storage/status`
  - `GET /api/v1/storage/mock`
  - `POST /api/v1/storage/run`

## Runtime behavior

- `USE_REAL_STORAGE=1` enables the real path reported by `status`
- `STORAGE_STORAGE_DIR` changes the local storage root
- `run` falls back to the mock response when no usable payload is provided or lookup fails and fallback is allowed

## Key files

- `app.py` - standalone FastAPI app factory for tests and embedding
- `router.py` - API routes
- `service.py` - artifact workflow
- `repository.py` - local persistence adapter
- `schemas.py` - request/response DTOs

## Testing

```bash
pytest tests/modules/storage -v
```

## Integration notes

See `INTEGRATION_NOTES.md` for the handoff checklist for the integrator agent.

