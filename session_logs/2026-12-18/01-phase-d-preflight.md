# Phase D expected-score selection — contract, history stage and preflight

## TL;DR

- **Worked on** the Phase D full-lifecycle contract, the runner and tests, the historical F3-A fold feasibility stage and two preflights.
- **Outcome** Historical folds (2018, 2019, 2021) are feasible and pass every frozen check with no material-concern flag. E4 is eligible for F3-A and the blend. Two preflights are byte-identical. Parent readiness is unresolved: 81 of 3,483 rows per parent have `cutoff_utc` equal to `kickoff_utc`.
- **Plan contract** [Phase D](../../docs/plans/2026-12-18/phase-d-expected-score-selection.md)
- **Blockers** Owner decision on the cutoff definition (one microsecond before the week's first kickoff, or relax the schema rule to `<=`). No declaration, look 11, 2026 access or push happened.
- **Next** Owner decides the cutoff definition, then authorizes the declaration (`declare --authorized`) and look 11.

**tags:** ["research", "v6", "phase-d"]

## Context and decisions

Contract committed at `6c49dfa1` before any fit. Runner and tests committed at `1b6a661d`. History stage `phase-d-history-1b6a661d4975` and preflight stage `phase-d-preflight-1b6a661d4975` ran on that clean commit. Look 8's F3-A 2022–2025 was reproduced bitwise. The ledger still has 10 looks.

## Validation

- [x] 198 focused tests (Phase D, look 7, forecast parent, F3).
- [x] Preflight receipts byte-identical across two runs.
