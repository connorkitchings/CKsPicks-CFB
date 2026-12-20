# Session: V6 claim-matched control validation (Task 3)

## TL;DR

- **Worked On:** Built the outcome-free deranged-increment control and ran the single synthetic validation.
- **Outcome:** Verdict FAIL (V4 control spread 0.37 to 0.44 points against the 0.02 limit; V2 unsupported). Amendment 21 stays inoperative; no retune or rerun.
- **Plan Contract:** [`docs/plans/2026-12-20/v6-completion-contract.md`](../../docs/plans/2026-12-20/v6-completion-contract.md)
- **Approval / Status:** Task 3 authorized by owner on 2026-12-20; executed once.
- **Blockers:** None
- **Next:** Owner decides whether any further validation is authorized.

**tags:** ["research", "v6", "claim-control"]

## Context and Decisions

- Builder in `claim_control.py` (donor index per game moves home and away together; reuses `stratum_seed` and `_derange_stratum` from `e2_placebo`). Simulation and verdict logic in `claim_control_validation.py`.
- Open definitions (clears, spread as range, per-candidate criteria, scenario decompositions) were fixed in code before the run and are listed in the contract Results section.

## Work Completed

- Code and tests committed (`ffc731a4c0db`) before the run; single run from the clean commit; receipt `claim-control-validation-ffc731a4c0db`.

## Files Modified

- `src/cks_picks_cfb/ratings_lab/claim_control.py`, `scripts/research/claim_control_validation.py`, `tests/research/test_claim_control.py`, this log, Results section of the contract.

## Validation

- [x] Focused tests (16 passed), `make check`
- [x] Ledger holds 13 looks before and after
- [x] `git diff --check`, `mkdocs build --strict`

## Amendments and Blockers

- None.

## Handoff Notes

- **Resume at:** Session complete
- **Watch out for:** Do not rerun with other settings; the receipt is the run of record.
