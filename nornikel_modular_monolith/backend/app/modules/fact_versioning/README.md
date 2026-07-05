# Fact Versioning Module

Standalone append-only versioning module for the modular monolith.

## Purpose

`fact_versioning` stores immutable snapshots for facts and keeps their lifecycle history through version records and append-only events.

It does not physically delete old versions. When new versions are created, the previous active version becomes `superseded`.

## Supported fact types

- `entity`
- `relation`
- `validation_result`
- `confidence_result`
- `contradiction`
- `claim`

## Version statuses

- `active`
- `superseded`
- `archived`
- `rejected`

## Endpoints

- `GET /api/v1/fact_versioning/health`
- `GET /api/v1/fact_versioning/status`
- `GET /api/v1/fact_versioning/mock`
- `POST /api/v1/fact_versioning/run`
- `POST /api/v1/fact_versioning/create-version`
- `GET /api/v1/fact_versioning/facts/{fact_id}/versions`
- `GET /api/v1/fact_versioning/versions/{version_id}`
- `POST /api/v1/fact_versioning/compare`
- `POST /api/v1/fact_versioning/archive`
- `POST /api/v1/fact_versioning/reject`

## Notes

- Snapshots are immutable.
- Status changes are recorded through events.
- The module remains standalone and easy to hand over to the integrator.
