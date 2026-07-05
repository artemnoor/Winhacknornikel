# Search Integration Notes

## Behavior

- standalone full-text search on locally indexed records
- read-only query path; index endpoint updates the local index only
- provenance is preserved on results
- mock fallback remains available

## Integration

- wire the module into the monolith only when the integrator is ready
- keep shared DTOs unchanged unless a separate stop is approved
- semantic search belongs to a later module
