# Session: V6 research completion program planning

## TL;DR

- **Worked On:** Persisted the owner's program contract for the remaining V6 research.
- **Outcome:** Draft contract saved and linked from the plan index, roadmap and docs navigation. No implementation.
- **Plan Contract:** [`docs/plans/2026-12-14/v6-research-completion.md`](../../docs/plans/2026-12-14/v6-research-completion.md)
- **Approval / Status:** Draft. The program and its section 4 proposed defaults await the owner's approval.
- **Blockers:** The 2026 holdout inventory (Phase A2) needs approval of the Draft Task 4 amendment to the holdout replay contract.
- **Next:** Run the already approved F3 possession preflight in a fresh Terra session (section 5 of the contract).

**tags:** ["planning", "v6", "research"]

## Context and Decisions

- Starting point: local `dev` at `4934d334`, after look 7 closed with V5 retained.
- Owner decisions of 2026-12-14: investigate both F3 and F1 before expected-score selection closes; prepare the 2026 inventory early after separate amendment approval; the horizon extends through finalist selection and holdout testing.
- Pending approval: the four proposed defaults in section 4 of the contract.

## Work Completed

- Saved the contract with repository metadata and relative links; updated the index, roadmap and navigation.

## Files Modified

- `docs/plans/2026-12-14/v6-research-completion.md` — new Draft contract
- `docs/plans/index.md` — current execution row
- `docs/planning/v6-roadmap.md` — pointer to the program contract
- `mkdocs.yml` — navigation entry
- `session_logs/2026-12-14/01-v6-research-completion-planning.md` — this log

## Validation

- [x] `uv run mkdocs build --strict --quiet`
- [x] `git diff --check`

## Amendments and Blockers

- None.

## Handoff Notes

- **Resume at:** Session complete.
- **Watch out for:** The program contract does not authorize any scoring look, 2026 read or Production change.
