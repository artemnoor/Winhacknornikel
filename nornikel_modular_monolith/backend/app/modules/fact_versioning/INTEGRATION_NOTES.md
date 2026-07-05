# Fact Versioning Integration Notes

## What this module stores

- full version snapshots
- audit trail fields
- append-only lifecycle events

## Lifecycle behavior

- creating a new version marks the previous active version as `superseded`
- archiving keeps the version but changes its status to `archived`
- rejecting keeps the version but changes its status to `rejected`

## Important

- no physical deletion
- no overwrite of immutable version snapshots
- no `green`, `verified`, or `human_approved` statuses here

## Integration checklist

- keep the module standalone
- do not change shared DTOs without a separate stop
- let `expert_review` create human-approved versions later
