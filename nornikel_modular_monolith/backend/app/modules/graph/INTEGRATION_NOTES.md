# Graph Integration Notes

## What this module does

- builds a graph from all upstream modules
- keeps candidate, weak, missing, conflict, disputed, rejected, green, and human-approved statuses
- stores provenance on every node and edge

## Important behavior

- NetworkX is the primary backend
- Neo4j is not required now
- graph does not set green/human_approved on its own
- review and contradiction nodes are preserved as first-class graph objects

## Integration checklist

- keep the module standalone
- do not change shared DTOs without a separate stop
- wire it into the monolith only when the integrator is ready
