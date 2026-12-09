# Session: descriptive EPA adoption contract (Increments 6–10)

## TL;DR

- **Worked On:** Wrote the second EPA contract, covering possession and team aggregation, opponent adjustment, a frozen `resume_v2` serving set with a 2026 Preview rehearsal, and the website migration.
- **Outcome:** Contract approved at revision 2. Plans index, V6 roadmap and the pilot contract link to it.
- **Plan Contract:** [`docs/plans/2026-12-09/cfbfastr-epa-adoption.md`](../../docs/plans/2026-12-09/cfbfastr-epa-adoption.md)
- **Approval / Status:** Approved. Owner accepted revision 2 on 2026-12-09.
- **Blockers:** None. Increments 9–10 migration, lake writes and activation wait for the verified December 13 close.
- **Next:** EPA Increment 6, possession EPA components (lab, 2021), in its own `implement-plan` session.

**tags:** ["epa", "planning", "contract"]

## Context and Decisions

- The December 9 decision gate approved complete possessions and a go to planning Increments 6–10.
- Owner choices: a new frozen projection set where EPA replaces PPA; 2021 in the lab and 2026 for serving; labels "EPA/play" and "EPA/poss".
- Revision 2 added an executable post-close rehearsal, a Silver-sourced field-position bin, a play-level ledger join separating attribution from inclusion, one adjustment path and denominator per metric, a frozen serving contract with deployment order, and an automation guard fix (`final_released` in `scripts/ops/weekly_automation.py` only recognizes the committed final manifest).

## Work Completed

- Wrote the contract and updated the three linking documents.

## Files Modified

- `docs/plans/2026-12-09/cfbfastr-epa-adoption.md` — new contract
- `docs/plans/index.md` — new Approved row; pilot row links to it
- `docs/planning/v6-roadmap.md` — next action is EPA Increment 6
- `docs/plans/2026-12-08/cfbfastr-epa-pilot.md` — header and roadmap link to the contract

## Validation

- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`

## Amendments and Blockers

- None.

## Handoff Notes

- **Resume at:** EPA Increment 6.
- **Watch out for:** nothing is pushed before the verified December 13 close and the owner's push instruction.
