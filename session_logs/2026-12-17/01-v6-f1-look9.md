# Session: F1 declaration and scoring look 9

## TL;DR

- **Worked On:** Declared the F1 solver from the approved amended preflight, scored the single authorized look (ledger look 9) and reproduced it.
- **Outcome:** Step A early specialist, step B Retain, step C Close; **no survivor**. B's cumulative total MAE is 0.174 worse than Operational V5 (limit 0.10). Recommended: keep V5, promote nothing.
- **Plan Contract:** [`docs/plans/2026-12-15/f1-rating-solver.md`](../../docs/plans/2026-12-15/f1-rating-solver.md#f1-scoring-results-look-9-2026-12-17)
- **Approval / Status:** Approval 3 granted by the owner on 2026-12-17 and executed. Disposition awaits the owner.
- **Blockers:** None
- **Next:** Owner decides the disposition. Phase C and any follow-up F1 proposal need separate approval.

**tags:** ["research", "v6", "f1"]

## Context and Decisions

- The owner accepted the runner's exact inclusive cumulative comparisons over the simulation's `1e-12` tolerance; recorded in the approval record.
- Declaration used `--preflight-stage ratings-lab/v1/runs/f1-solver-preflight-ea39624e8adf/preflight.json`, committed locally as `853eb52a` before scoring.

## Work Completed

- Run `f1-solver-853eb52a94e6`; ledger now has 9 looks, exactly one F1 entry.
- `report` from the same commit returned identical results and registered no look.
- Results recorded in the contract, roadmap (next action, exposure table), plan index.

## Files Modified

- `conf/research/offseason_2027/f1_rating_solver.json` (new)
- `docs/plans/2026-12-15/f1-rating-solver.md`, `docs/planning/v6-roadmap.md`, `docs/plans/index.md`

## Validation

- [x] Pre-checks: clean tree, ledger at 8, no declaration, stage SHA and module hashes unchanged
- [x] Score and report identical; one new ledger entry
- [x] Same three Accelerate matmul flags in both runs; every decision quantity finite
- [x] `mkdocs build --strict` and `make check` on `dev`

## Amendments and Blockers

- None.

## Handoff Notes

- **Resume at:** owner decision on the F1 disposition.
- **Watch out for:** any further F1 look would be a new contract and a new ledger look. Nothing is pushed.
