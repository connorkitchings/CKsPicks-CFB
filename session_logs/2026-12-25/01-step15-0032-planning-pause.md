# Session: Step 1.5 migration 0032 planning, paused for strategic review

## TL;DR

- **Worked On:** read-only planning for Step 1.5 stages 1a to 1c, then closeout.
- **Outcome:** the owner paused implementation for a strategic project and roadmap review. The proposal is saved as a Draft.
- **Plan Contract:** [`docs/plans/2026-12-25/step15-migration-0032.md`](../../docs/plans/2026-12-25/step15-migration-0032.md)
- **Approval / Status:** Draft. The earlier same-day approval of offline stages 1a to 1c is on hold; implementation needs a new authorization.
- **Blockers:** outcome data stays blocked for every consumer until 0032 is applied and verified on the branch it reads.
- **Next:** strategic review. Do not start 0032 or identity tooling before it concludes.

**tags:** ["history", "step-1.5", "planning"]

## Completed versus proposed

**Completed before this session** (unchanged by it): R2, Preview and Production hold ledger sequence 8, 102,815 events ([Production evidence](../../docs/plans/2026-12-24/evidence/track-o-production/README.md)).

**Completed in this session:** code and evidence reading, this log, the Draft plan and one plans-index row.

**Proposed only, none started:** migration 0032, its guarded apply paths and tests, the disposable rehearsal, identity tooling for 140 games, coverage certification requirements, the four approval packages and private-directory cleanup.

No database or R2 connection, outcome or held-data read, deletion, remote change or push.

## Discoveries

- **A conflicted outcome key cannot be corrected.** `replay.py` refuses the correction, and refuses further records after one. Item 2 of the [view-defect proposal](../../docs/plans/2026-12-24/step15-track-o-view-defects-proposal.md) guards a state a valid ledger cannot hold, and conflicts have no resolution path.
- **Only one of the known 0031 defects affects current data.** Grade events lack the columns `history.grade` reads, so three columns are empty and `grades_for()` returns nothing for all 8,862 grades. The correction and conflict defects are latent: the data has neither.
- **An ordinary migration run applies everything in `contracts/migrations/`,** and disposable archive restores (`pg_disposable.py`) read the same directory. A 0032 file placed there is not gated.
- **Adding 0032 touches pinned checks:** the 0031 schema fingerprint and loaders require 0032 absent, and a test requires the tail of `contracts/schema.sql` to equal the migration files verbatim.
- **The draft SQL's coverage view is thinner than the G4a measurement.**
- **Pinned denominators:** 1,263 games in scope (2025: 762 FBS-vs-FBS regular, 46 postseason, 126 FBS-vs-FCS regular; 2026: 329 FBS-vs-FBS regular), 446 held, 8 CFP excluded. There is no 2026 FBS-vs-FCS list.
- **Private directories:** the three ledger copies are identical. The G4b directory also holds `lock-1..7.json` and bucket snapshot listings that are not committed verbatim; whether committed receipts fully contain them was not checked.

## Outstanding decisions

1. Whether 0032 proceeds as scoped, smaller (for example the grade columns and current-result views first) or after other roadmap work.
2. Whether conflicted outcomes need a resolution path, which would change replay rules and the contract.
3. How a not-yet-deployed migration is kept out of ordinary runs.
4. Whether 2026 FBS-vs-FCS and CFP games belong in coverage denominators.
5. Whether to delete the three private directories.
6. When and how to push local `dev`.

## Implementation risks

- **Unpushed work:** local `dev` was 252 commits ahead of `origin/dev`, 0 behind, as of the last fetch, before this session's commit. It exists only locally as far as this check shows, and the weekly automation also commits to `dev`.
- **PostgreSQL versions:** this machine has 14.25, Production runs 18.7. The owner approved a temporary 18.7 download during planning; it was not downloaded, so reconfirm when work resumes.
- **Preview URLs:** both must now meet the Production URL rules, including required SSL; the real values are untested.
- **Schedule append:** existing append and load commands are pinned to specific objects and heads, so manifest 9 needs new tooling.
- **Unmeasured:** the `identity_unmatched` coverage gap.

## Files Modified

- `docs/plans/2026-12-25/step15-migration-0032.md`: new Draft plan.
- `docs/plans/index.md`: one row under Deferred.
- `session_logs/2026-12-25/01-step15-0032-planning-pause.md`: this log.

Not changed: project roadmap, Step 1.5 contract, next-session plan, `docs/status.md`.

## Validation

- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`

## Amendments and Blockers

- None registered.

## Handoff Notes

- **Resume at:** the strategic review. Inputs: the Draft plan, the [next-session plan](../../docs/plans/2026-12-24/step15-next-session-plan.md), the [remaining work](../../docs/plans/2026-12-24/step15-remaining-work.md) and the [project roadmap](../../docs/planning/project-roadmap.md).
- **Watch out for:** preserve `step15-g3-`, `step15-g4b-` and `step15-preview-outcomes-2026-12-24` under `~/cks-private/`; keep the outcome-consumer block.
