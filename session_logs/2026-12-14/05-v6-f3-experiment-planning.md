# Session: V6 F3 possession team-score experiment planning

## TL;DR

- **Worked On:** Planned the Phase B1 experiment and persisted it as a Draft contract.
- **Outcome:** Three nested possession corrections to the frozen scores-only ridge, one placebo per step, one exploratory look. Nothing implemented, fit or scored.
- **Plan Contract:** [`docs/plans/2026-12-14/f3-possession-team-score.md`](../../docs/plans/2026-12-14/f3-possession-team-score.md)
- **Approval / Status:** Draft. The owner approved the direction, the three design choices and clarifications A–D, not implementation.
- **Blockers:** None.
- **Next:** Owner implementation approval, then preflight and the coverage gate in a fresh session.

**tags:** ["v6", "f3", "planning"]

## Context and Decisions

- Decisions, thresholds and open items are in the contract.
- Owner-confirmed: `n` is usable games per measure and unit; retention needs Holm p < 0.05 and a positive unadjusted block 95% lower bound; a passing placebo pauses the whole family.
- Weekly ridge coefficients can be recovered without editing the benchmark code (in-memory check, contract section on component reconstruction).

## Work Completed

- Draft contract, plan index row, navigation entry and roadmap next action.

## Files Modified

- `docs/plans/2026-12-14/f3-possession-team-score.md` — new Draft contract
- `docs/plans/index.md`, `mkdocs.yml`, `docs/planning/v6-roadmap.md` — links and next action
- `session_logs/2026-12-14/05-v6-f3-experiment-planning.md` — this log

## Validation

- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`

## Amendments and Blockers

- None.

## Handoff Notes

- **Resume at:** contract approval.
- **Watch out for:** the coverage gate on active corrections (`n ≥ 2`) runs before any look is registered.
