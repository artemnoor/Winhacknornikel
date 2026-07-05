# Graph Module

Standalone knowledge graph module backed by NetworkX.

## Purpose

`graph` builds a knowledge graph from entities, relations, confidence results, validation results, contradictions, expert review results, and fact versions.

It preserves all statuses and provenance and does not invent `green` or `human_approved` values on its own.

## Backend

- NetworkX: primary backend
- Neo4j: optional future adapter

## Export formats

- JSON
- GraphML
- Cytoscape-compatible JSON

## Endpoints

- `GET /api/v1/graph/health`
- `GET /api/v1/graph/status`
- `GET /api/v1/graph/mock`
- `POST /api/v1/graph/run`
- `POST /api/v1/graph/build`
- `POST /api/v1/graph/upsert`
- `GET /api/v1/graph/documents/{document_id}`
- `GET /api/v1/graph/nodes/{node_id}`
- `GET /api/v1/graph/edges/{edge_id}`
- `GET /api/v1/graph/stats`
- `POST /api/v1/graph/export`
