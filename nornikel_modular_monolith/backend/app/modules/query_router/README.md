# Query Router Module

Standalone rule-based query router for the modular monolith.

## What it does

- classifies user questions into routeable query types
- chooses a target module or workflow using lightweight heuristics
- returns a suggested payload and fallback routes
- keeps a mock fallback for safe use

## Routes

- `search`
- `semantic_search`
- `graph_query`
- `graph`
- `validation`
- `contradictions`
- `expert_review`

## Query types

- `keyword_search`
- `semantic_search`
- `graph_query`
- `path_query`
- `comparison_query`
- `numeric_filter_query`
- `conflict_query`
- `expert_review_query`
- `summary_query`

## Endpoints

- `GET /api/v1/query_router/health`
- `GET /api/v1/query_router/status`
- `POST /api/v1/query_router/route`
- `POST /api/v1/query_router/run-query`
