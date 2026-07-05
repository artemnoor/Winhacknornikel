# Expert Review Integration Notes

## What this module stores

- review actions
- audit trail fields
- selected contradiction resolution details
- optional selected fact version references

## Important behavior

- only privileged reviewer roles can make `approve` produce `green`
- `reject` keeps data and only changes status
- `request_changes` produces `needs_revision`
- `mark_as_disputed` produces `disputed`
- `resolve_contradiction` stores reviewed conflicts and decision metadata

## Integration checklist

- keep the module standalone
- do not change shared DTOs without a separate stop
- keep `green` generation here only for human-approved actions
