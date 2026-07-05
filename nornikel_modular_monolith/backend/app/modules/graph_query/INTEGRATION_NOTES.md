# Graph Query Integration Notes

## Behavior

- read-only on top of graph documents produced by the `graph` module
- uses `NetworkX` for traversal and path search
- preserves provenance and explain payloads
- does not mutate graph state

## Integration

- point `graph_cache_dir` at the standalone graph module cache
- keep shared DTOs unchanged unless a separate stop is approved
- wire into the monolith only when the integrator is ready
