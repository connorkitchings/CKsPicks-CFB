# Session: V6 Increment 5 expected-score selection

## TL;DR

- **Worked On:** the approved expected-score selection contract, from the SPA/MCS module and runner to the one scoring look and its checkpoint.
- **Outcome:** **paused for diagnosis**, V5 retained. The composite (P3 margin, R1 total) won the rule but did not beat its placebo (−0.029, block 95% −0.070 to +0.009). Ledger look 7. Nothing adopted.
- **Plan Contract:** [`docs/plans/2026-12-13/expected-score-selection.md`](../../docs/plans/2026-12-13/expected-score-selection.md)
- **Approval / Status:** owner approval 2026-12-13; Implemented.
- **Blockers:** None.
- **Next:** owner decision on the pause. Holdout export and F3 preflight remain unapproved. `dev` is not pushed.

**tags:** ["v6", "research", "ratings-lab"]

## Context and Decisions

- Preflight ran at `973f133f`; declaration `de412658`; run `expected-score-selection-de4126589ae4`.
- At approval the owner corrected the SPA zero-variance sentence and added three requirements (full population check, saved parent agreeing with the placebo outcome, complete reference fixtures). They are recorded as contract amendments.
- Implementation choices fixed before the declaration are listed in the contract under the family tests.
- `report` works only with the declaration commit checked out, because the ledger entry's commit must equal HEAD.

## Work Completed

- SPA/MCS module with `arch==8.0.0` reference fixtures; selection runner and tests.
- Preflight: exact parity on 3,483 keys, identical stage hash on rerun.
- One scoring look, reproduced by `report`; contract Results, roadmap, exposure table and plan index.

## Files Modified

- `src/cks_picks_cfb/ratings_lab/multiple_comparisons.py`: SPA and MCS.
- `scripts/research/expected_score_selection.py`: runner.
- `tests/ratings_lab/test_multiple_comparisons.py`, its fixtures and `tests/ratings_lab/test_expected_score_selection.py`.
- `conf/research/offseason_2027/expected_score_selection.json`: declaration.
- `docs/plans/2026-12-13/expected-score-selection.md`, `docs/plans/index.md`, `docs/planning/v6-roadmap.md`.

## Validation

- [x] `make check` (3,556 passed, 19 skipped; web checks passed)
- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`
- [x] Ledger holds exactly one `v6_expected_score_selection` look (total 7)

## Amendments and Blockers

- See the contract's amendments. No gate, formula, winner rule or control changed.

## Handoff Notes

- **Resume at:** Session complete.
- **Watch out for:** `r1` alone failed the per-season and early-week gates, and two placebos cleared all V5 gates.
