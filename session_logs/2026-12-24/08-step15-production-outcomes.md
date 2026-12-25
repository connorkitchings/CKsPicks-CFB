# Session: Step 1.5 Track O Production projection (G3)

## TL;DR

Loaded ledger sequences 7 and 8 (11,248 events) into Production; 102,815 total, matching the R2 ledger. Serving data and public health unchanged. No migration, owner connection, R2 write or push.

## Commits

- `6eb6dc54` Production outcome projection tool and Preview target pin. **Reviewed commit the live stages ran from.**

- `fix(history)`: the Preview migration path also enforces the pinned target. Made after the load; reviewed; `make check` 6,555 passed, 21 skipped.

## Review and checks

Two independent reviews, no blockers ([evidence](../../docs/plans/2026-12-24/evidence/track-o-production/README.md)). `make check`: 6,549 passed, 21 skipped, web checks passed. No workflow queued or running immediately before the load.

## Next

[Next-session plan](../../docs/plans/2026-12-24/step15-next-session-plan.md): migration 0032, the 140 schedule identities, coverage certification. Outcome consumers stay blocked.

- **Watch out for:** private run directories under `~/cks-private/` hold scores and grades until the owner approves deletion.
