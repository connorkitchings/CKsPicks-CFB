# Session: V6 Phase F declaration, Stage A1

## TL;DR

- **Worked On:** the Decision E execution contract, one operator check utility and its synthetic tests.
- **Outcome:** implemented, accepted by Codex with one correction and integrated into local `dev`; not pushed.
- **Plan Contract:** [`docs/plans/2026-12-27/v6-phase-f-declaration.md`](../../docs/plans/2026-12-27/v6-phase-f-declaration.md)
- **Approval / Status:** owner approved revised Stage A1 only, 2026-12-27, after Codex accepted the simplified plan; owner approved local integration after Codex's independent review.
- **Blockers:** `None`
- **Next:** synchronize and push `dev` and review CI in a separate non-research session, once approved.

**tags:** ["research", "v6", "phase-f"]

## Context and Decisions

- Baseline local `dev` `a643b2d7`, worktree `.worktrees/connor-v6-phase-f-declaration`, branch `connor/v6-phase-f-declaration`.
- Reused the Phase F derivation and declaration checks; no separate validator, schema or preservation script.
- The Week 12 schedule pin is expected to be `w12_v2` from committed records and is not confirmed from the inputs manifest.

## Work Completed

- Codex review correction: `git add` and `git commit` in the step 2 procedure are separate commands.
- Contract with workflow, expected pins, step 2 commands, approval wording, optional backup and the access deviation.
- `check.py` (`before`, `after`) and `test_check.py`; plans index row.

## Files Modified

- `docs/plans/2026-12-27/v6-phase-f-declaration.md`: new contract.
- `docs/plans/2026-12-27/v6-phase-f-declaration/check.py`, `test_check.py`: new.
- `docs/plans/index.md`: one row.
- This log.

## Validation

- See the contract's Stage A1 record.

## Amendments and Blockers

- `None`

## Handoff Notes

- **Resume at:** workflow step 1, synchronization and CI.
- **Watch out for:** `test_check.py` is outside `tests/`; run it with the command in the contract.
