# Expert Review Module

Standalone expert review module for the modular monolith.

## Purpose

`expert_review` is the first module that can set `green` / `human_approved`, but only when the action is `approve` and the reviewer role is privileged.

## Privileged roles

- `expert`
- `lead_expert`
- `admin`

## Actions

- `approve`
- `reject`
- `request_changes`
- `mark_as_disputed`
- `resolve_contradiction`
- `add_comment`

## Endpoints

- `GET /api/v1/expert_review/health`
- `GET /api/v1/expert_review/status`
- `GET /api/v1/expert_review/mock`
- `POST /api/v1/expert_review/run`
- `POST /api/v1/expert_review/review`
- `POST /api/v1/expert_review/approve`
- `POST /api/v1/expert_review/reject`
- `POST /api/v1/expert_review/request-changes`
- `POST /api/v1/expert_review/resolve-contradiction`
- `GET /api/v1/expert_review/pending`
- `GET /api/v1/expert_review/documents/{document_id}`
- `GET /api/v1/expert_review/reviews/{review_id}`

## Notes

- Only `approve` can produce `green`.
- Non-privileged approval requests do not become `green`.
- Review actions are append-only audit events.
