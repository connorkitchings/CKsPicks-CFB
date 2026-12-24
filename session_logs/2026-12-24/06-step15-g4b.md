# Session: Step 1.5 Track O G4b ledger append

## TL;DR

Appended the seven approved objects to the R2 game-history ledger: 2,386 results and 8,862 grades, head sequence 6 to 8, 74,802,195 bytes. Verified and rebuilt from the downloaded ledger. No Neon write, no new outcome source read, no push.

## Commits

- `330a069a` amendment A9 (approval).
- `40d3915a` bound append command and schedule identity proposal.
- `1ca0a3db` stop on a vanished receipted object; refusal tests. **Reviewed commit the live stages ran from.**

## Review and checks

Independent review passed `40d3915a` with two should-fix items, both fixed, and passed `1ca0a3db`. `make check` on `1ca0a3db`: 6,452 passed, 21 skipped, web checks passed. No weekly run was queued or in progress.

## Live work

See [evidence](../../docs/plans/2026-12-24/evidence/track-o-g4b/README.md). One pre-write question: 40 objects under the ledger prefix where 33 were expected; the other 7 are the preserved legacy forecast export.

## Cleanup

The G4a private directory was deleted after verification. The G4b run directory is retained outside the repository.

## Next

Owner decision on the [Preview projection request](../../docs/plans/2026-12-24/step15-track-o-preview-request.md).
