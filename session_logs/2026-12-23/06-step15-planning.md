# Session: Step 1.5 game history ledger planning

## TL;DR

- **Worked On:** Contract for the Step 1.5 game-history ledger, produced in three review rounds, then persisted.
- **Outcome:** Contract approved 2026-12-23 (revision 3) and committed. No code, production, R2 or Neon change.
- **Plan Contract:** [`step15-game-history-ledger.md`](../../docs/plans/2026-12-23/step15-game-history-ledger.md)
- **Approval / Status:** Owner-approved with final corrections (see round 3).
- **Blockers:** None for Track P read-only work; G1 (lock rule and preservation write) gates the first live write.
- **Next:** Fresh session runs Track P only.

**tags:** ["step-1.5", "game-history", "ledger", "planning"]

## Baseline

Local `dev` at `8b39dfaf`; worktree branch `connor/actions-artifact-live-write` equal to it.

## Rounds

1. **Draft.** R2 append-only event log with a Neon projection. Its storage estimate was withdrawn (now measured in Stage 1b). It also treated "56 of 775" as one coverage figure.
2. **Revision 2 (nine owner requirements).** Two independent evidence axes, a standalone outcome-blind Track P for legacy forecasts, manifest chain safety, outcome-blind choke point, exact market snapshots, catalog and activation snapshots, restore drill, website scope, and storage measurement before any size commitment.
3. **Final refinements and corrections.**
   - Track P counts reconciled separately (games, runs, targets, physical rows).
   - Exact market snapshots with benchmark lineage; G4 split into G4a (read) and G4b (R2 write).
   - Catalog restore tested in disposable PostgreSQL.
   - Replaced the "abandoned sequence listed in a later manifest" scheme with one conditionally created finalization record per sequence declaring `COMMITTED` or `ABANDONED`, so recovery and abandonment compete for the same key. Readers accept only that decision; concurrent recovery versus abandonment is tested.
   - Catalog recovery requires an explicit disposition per release (`bundled`, `metadata_only`, `irrecoverable`) instead of a full bundle for every pointer.
   - Any real R2 conditional-write probe needs authorization in its write gate (G2 for the ledger prefix); Stage 1 uses the fake R2 only.

## Corrected claim

Earlier text compared 56 against 775 as if both measured the same thing. They are different axes: 775 forecasts are `ORIGINAL_PUBLISHED` as publication evidence, and 56 are `ORIGINAL_PUBLISHED` on reproducibility (719 `VERIFIED_EQUIVALENT_COPY`, 7,377 `NOT_VERIFIED`). Source: `docs/plans/2026-12-21/game-coverage-report.md`.

## Decisions and gates

O1 to O4 stand. G1 (Track P lock and write), G2 (size budget, conditional create, probe), G3 (Production migration and load), G4a and G4b (outcome read, outcome R2 write), G5 (2026 dataset catalog write), G6 (website).

## Next prompt

`implement-plan` on `docs/plans/2026-12-23/step15-game-history-ledger.md`, Track P only (P1 to P5), stopping at G1 and at any P1 stop condition.
