# Session: Step 1.5 Track O Preview projection

## TL;DR

Loaded ledger sequences 7 and 8 (11,248 events) into Preview; 102,815 total, matching the R2 ledger. No Production connection, R2 write, migration or push.

## Commits

- `2b9a95c1` Preview outcome projection tool. **Reviewed commit the live stages ran from.**

## Review and checks

Independent review passed with no must-fix and four [should-fix items](../../docs/plans/2026-12-24/evidence/track-o-preview/README.md#review-findings-to-fix-before-production), carried to the Production tooling. `make check`: 6,476 passed, 21 skipped, web checks passed. No weekly run was queued or in progress.

## Change during the session

The private Preview target receipt was gone; identity used committed evidence instead. The earlier schedule identity proposal named the wrong catalog source and was corrected.

## Next

Owner decision on the [Production G3 request](../../docs/plans/2026-12-24/step15-track-o-production-request.md). The private run directories are retained until then.
