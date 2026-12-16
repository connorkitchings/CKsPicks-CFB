# Session: V6 F1 implementation and non-scoring preflight

## TL;DR

- **Worked On:** implemented the F1 joint rating solver and its gated runner, mirrored three lineage tables, ran the preflight and its rerun, and investigated the 2015 warm-up scale.
- **Outcome:** every preflight stop gate passed and the rerun was byte-identical. Joint pass power is near zero, and the raw 2015 scale removes most of the learned carryover in the tiered prior. No declaration, no look; the ledger ends at look 8.
- **Plan Contract:** [`docs/plans/2026-12-15/f1-rating-solver.md`](../../docs/plans/2026-12-15/f1-rating-solver.md)
- **Approval / Status:** owner, 2026-12-16 (implementation and non-scoring preflight only); In Progress.
- **Blockers:** owner review of the preflight (§14, approval 2).
- **Next:** owner decides on thresholds (dated amendment or not) and on the 2015 tier-learning recommendation, then whether to authorize declaration and look 9.

**tags:** ["v6", "f1", "preflight"]

## Context and Decisions

- The lineage observations, priors and terminal tables were not local; the authorized one-time read-only Preview R2 mirror fetched them into the lab.
- V5's certified priors can lack one role of a team. The fallback now fills V5's (0, 1) per team-unit; V5's own states used exactly that for all 11.
- Readings that need a look are listed in the contract's preflight results.

## Work Completed

- `joint_solver.py`: solver, evidence grouping, priors, controls, ISE, uncertainty, transforms and decision rules.
- `f1_rating_solver.py`: `mirror`, `preflight`, `declare`, `score`, `report`. Only `mirror` and `preflight` were run.
- Preflight stage `f1-solver-preflight-1296008ac2bc` and its rerun receipt.
- Contract results, roadmap, exposure table, plan index and research completion program updated.

## Files Modified

- `src/cks_picks_cfb/ratings_lab/joint_solver.py`, `scripts/research/f1_rating_solver.py`, `tests/ratings_lab/test_f1_rating_solver.py`
- `docs/plans/2026-12-15/f1-rating-solver.md`, `docs/plans/index.md`, `docs/plans/2026-12-14/v6-research-completion.md`, `docs/planning/v6-roadmap.md`

## Validation

- [x] `make test` (3,721 passed, 37 skipped), `uv run ruff check`, `uv run mkdocs build --strict`, `git diff --check` before the preflight.
- [x] `preflight` run twice with byte-identical receipts.
- [x] `make check` on `dev` after the merge (3,739 passed, 19 skipped).
- [x] `git diff --check`.

## Amendments and Blockers

- No new amendment. No design change.

## Handoff Notes

- **Resume at:** owner review of the preflight.
- **Watch out for:** later docs commits moved `HEAD`, so pass `declare --preflight-stage ratings-lab/v1/runs/f1-solver-preflight-1296008ac2bc/preflight.json`. A change to any pinned module needs a new preflight. `score` registers look 9 and cannot be repeated.
- Lab commands need `CFB_LAB_LOCAL_ROOT=$HOME/cfb_ratings_lab_v6`.
