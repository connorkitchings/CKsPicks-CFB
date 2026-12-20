# Session: V6 historical scorecard (Task 2)

## TL;DR

- **Worked On:** Task 2 of the V6 completion contract: the historical scorecard readout (tables T1 to T6) under protocol amendment 20.
- **Outcome:** Readout `historical-scorecard-06a10df17eae` written with receipt and readout-register entry; a second full recomputation was byte-identical; all 54 reproduction anchors passed; ledger held 13 looks before and after.
- **Plan Contract:** [`docs/plans/2026-12-20/v6-completion-contract.md`](../../docs/plans/2026-12-20/v6-completion-contract.md); results in [`docs/plans/2026-12-20/v6-historical-scorecard.md`](../../docs/plans/2026-12-20/v6-historical-scorecard.md)
- **Approval / Status:** Approved by the owner 2026-12-20 (Tasks 2 to 4). Local commits on `connor/v6-historical-scorecard`; not pushed.
- **Blockers:** None. One anchor was stopped on and resolved by owner decision (see below).
- **Next:** Orchestrator merges the branch and applies the shared-doc updates (plans index, nav, contract status).

**tags:** ["research", "v6", "readout"]

## Context and Decisions

- The V5 team-score MAE anchor quoted as 9.586 is a double rounding of the registered 9.58545. The first run stopped on it; the owner ruled that the registered Phase D value is the gate. The declaration pins no rounded figure for it. The contract was not edited.
- Phase D registered its blend-over-V5 intervals with string `season-week` block labels, look 13 with numeric labels. The shared index for new pairs uses the numeric label; both registered conventions were reproduced.

## Work Completed

- `scripts/research/historical_scorecard.py` (declare, run, report), tests, declaration, results document.
- Commits: `f6e54267` code and tests, `06a10df1` declaration, `b8a20e45` results document; a follow-up renames the test file.

## Files Modified

- `scripts/research/historical_scorecard.py`, `tests/research/test_historical_scorecard_readout.py`, `conf/research/offseason_2027/historical_scorecard.json`, `docs/plans/2026-12-20/v6-historical-scorecard.md`, this log.

## Validation

- [x] `uv run pytest tests/research/test_historical_scorecard_readout.py` (13 passed, including the four negative cases and a real-lab anchor test)
- [x] `make check` (all tests pass; the new test file is named `test_historical_scorecard_readout.py` because `tests/test_historical_scorecard.py` already exists and the repository has no package `__init__` files, so equal basenames collide), `git diff --check`, `uv run mkdocs build --strict` (builds; only pre-existing INFO notices)
