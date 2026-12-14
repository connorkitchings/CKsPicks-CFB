# Session: V6 program approval and F3 possession preflight

## TL;DR

- **Worked On:** Recorded the owner's approval of the amended V6 research completion program, then implemented Phase A1.
- **Outcome:** Coverage table and overtime discrepancy receipt recorded. Offensive measurements are eligible to test from two prior FBS-vs-FBS games; no predictive claim.
- **Plan Contract:** [`docs/plans/2026-12-13/possession-team-score-preflight.md`](../../docs/plans/2026-12-13/possession-team-score-preflight.md), now Implemented.
- **Approval / Status:** Program approved by the owner 2026-12-14. The preflight was approved 2026-12-13.
- **Blockers:** None. The holdout Task 4 amendment stays separately pending.
- **Next:** Plan (do not run) the bounded F3 team-score experiment contract.

**tags:** ["v6", "f3", "preflight", "data-coverage"]

## Context and Decisions

- Results, evidence hashes and implementation choices are in the contract's Results section.
- Owner's preliminary direction for the F3 contract: game-drop finishing; defensive finishing stays closed; an explicit early-season fallback from cutoff-available information; shared overtime facts unchanged for F3; possession volume investigated separately from team strength where possible. Not an authorization to run.
- Open observation: known drives per team-game decline from 2015 to 2025. Not attributed to tempo until measurement consistency and coverage are evaluated.

## Work Completed

- `scripts/research/possession_preflight.py` (`mirror`, `run`) and 13 tests.
- Two column-shape fixes found on real data: wrapped `provider_record` captures and the byplay `quarter` column.
- Two runs from `b3b9bc8a` with identical hashes; per-game parity with Increment 3.
- Extra read-only check: game `401426553` has overtime plays only in the older per-game export.

## Files Modified

- `scripts/research/possession_preflight.py`, `tests/ratings_lab/test_possession_preflight.py`
- `docs/plans/2026-12-13/possession-team-score-preflight.md`, `docs/plans/index.md`, `docs/planning/v6-roadmap.md`
- `session_logs/2026-12-14/04-possession-preflight.md`

## Validation

- [x] `make check` (3,569 passed, 19 skipped, plus the web and dispatch checks)
- [x] `uv run pytest tests/ratings_lab/test_possession_preflight.py -q` (13 passed)
- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`
- [x] Two preflight runs, identical output hashes; receipt lists exactly the stage's 24 games

## Amendments and Blockers

- [Corrective amendment](../../docs/plans/2026-12-13/possession-team-score-preflight.md#corrective-amendment-2026-12-14) for five Ultrareview findings. No edit to `repeatable_signals.py`, `build_overtime_facts.py`, `src/`, certified labels, shared overtime facts or Production.

## Corrective follow-up

- Owner approved all five Ultrareview fixes; code and tests in `08c448d5`.
- Two corrected runs, identical hashes (stage `possession-preflight-08c448d5813e`). Only FBS-vs-FCS denominators, module hashes and the commit changed; the original stage is preserved.
- `mirror` not re-run against the Preview lake.
- 25 focused tests; `make check` 3,581 passed, 19 skipped.

## Handoff Notes

- **Resume at:** Session complete.
- **Watch out for:** Lab evidence exists only on this machine (durable lab storage is unprovisioned). Coverage is availability, not predictive value.
