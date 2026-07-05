# Graph Query Module

Standalone read-only query layer over the `graph` module.

## Purpose

`graph_query` answers traversal and explanation requests without mutating graph state.

## Supported queries

- neighbors
- shortest path
- all simple paths
- subgraph
- explain
- presets:
  - `material_process_chain`
  - `conflict_areas`
  - `human_approved_paths`
  - `document_knowledge_map`

## Endpoints

- `GET /api/v1/graph_query/health`
- `GET /api/v1/graph_query/status`
- `GET /api/v1/graph_query/mock`
- `POST /api/v1/graph_query/run`
- `POST /api/v1/graph_query/query`
- `GET /api/v1/graph_query/neighbors/{node_id}`
- `POST /api/v1/graph_query/path`
- `POST /api/v1/graph_query/subgraph`
- `POST /api/v1/graph_query/explain`

## Filters

- `document_id`
- `node_type`
- `edge_type`
- `status`
- `min_confidence`
- `include_conflicts`
- `include_rejected`
- `only_human_approved`
