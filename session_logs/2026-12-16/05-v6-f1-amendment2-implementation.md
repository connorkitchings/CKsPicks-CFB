# Session: implement F1 Amendment 2 and run the amended preflight

## TL;DR

- **Worked On:** Recorded the owner's approval of Amendment 2 (Policy B+), implemented it and ran the non-scoring preflight twice.
- **Outcome:** All stop gates passed; 11 receipts byte-identical on rerun. Ready to declare once approved.
- **Plan Contract:** [`docs/plans/2026-12-15/f1-rating-solver.md`](../../docs/plans/2026-12-15/f1-rating-solver.md)
- **Approval / Status:** Implementation and preflight approved. Declaration and scoring of look 9 are not.
- **Blockers:** None technical; approval 3 is outstanding.
- **Next:** Owner decides whether to declare and score.

**tags:** ["research", "v6", "f1"]

## Context and Decisions

- Owner judgment: B+ adopted although it missed the pre-declared cost condition by 0.2 points (5.2 against 5), in exchange for cutting the worst harmful-survivor probability from 24.4% to 2.1%; larger approximate single-step costs acknowledged.
- No declaration, scoring, real-candidate evaluation, 2026 input, R2 access or push.

## Work Completed

- 2015 excluded from tier learning; Policy B+ in step outcomes and eligibility; control `changed` counts and `numerics.json` in the preflight.
- Extended the numerical margin check to the four point-estimate limits.
- Preflight stage `f1-solver-preflight-ea39624e8adf`, SHA-256 `de18d04b5a18c3e41b9476d319b6557d23c4dbe941063f8dea7db40591652f16`.

## Files Modified

- `src/cks_picks_cfb/ratings_lab/joint_solver.py`
- `scripts/research/f1_rating_solver.py`, `scripts/research/f1_amendment2_analysis.py`
- `tests/ratings_lab/test_f1_rating_solver.py`, `tests/ratings_lab/test_f1_amendment2_analysis.py`
- `docs/plans/2026-12-15/f1-rating-solver.md`, `docs/plans/index.md`, `docs/planning/v6-roadmap.md`

## Validation

- [x] `make test` (3,794 passed, 37 skipped), ruff, `git diff --check`
- [x] Preflight twice from clean commit `ea39624e`, identical receipts
- [x] Parity, lineage and postseason audit unchanged from `1296008ac2bc`
- [x] Analysis dry run: unchanged except `input_hashes.json` and `numerics.json` (test count and line numbers)
- [x] Ledger still 8 looks; no `f1_rating_solver.json`

## Amendments and Blockers

- Amendment 2 approved and implemented. Readings are listed under the amended preflight results.

## Handoff Notes

- **Resume at:** approval to declare and score.
- **Watch out for:** `declare` needs `--preflight-stage` for the `ea39624e8adf` stage; editing any pinned module needs a new preflight. Runs need `CFB_LAB_LOCAL_ROOT=$HOME/cfb_ratings_lab_v6`.
