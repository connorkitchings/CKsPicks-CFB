# Session: fumble-EPA coverage planning

## TL;DR

- **Worked On:** characterized the 2026 `Fumble` plays that get no EPA, compared candidate rules and drafted a contract amendment.
- **Outcome:** recommendation is to retype each `Fumble` row from its play text inside the EPA path. Awaiting the owner's decision; no code, database, release or web change.
- **Plan Contract:** [`docs/plans/2026-12-09/cfbfastr-epa-adoption.md`](../../docs/plans/2026-12-09/cfbfastr-epa-adoption.md#fumble-coverage-policy)
- **Approval / Status:** planning approved by the owner; the policy is proposed.
- **Blockers:** owner decisions on the rule, the storage gate and rollback evidence (a).
- **Next:** on approval, implement and re-rehearse on Preview in a separate session.

**tags:** ["epa", "planning"]

## Context and Decisions

- Follows the [Preview rehearsal](02-epa-preview-rehearsal.md).
- The going-in recommendation (relabel from the next snap) was dropped: the label is mostly not lost fumbles, and that rule scores kickoffs and stub rows as scrimmage plays.
- The recorded concern that the dropped drives mostly went badly did not hold: restored drives average 0.25 EPA against 0.20 for retained ones.

## Work Completed

- Added a read-only analysis script and its report.
- Added the "Fumble coverage policy" section and a note under the rehearsal results.

## Files Modified

- `scripts/analysis/epa_fumble_coverage.py`: the analysis.
- `docs/plans/2026-12-09/cfbfastr-epa-adoption-evidence/fumble/`: `report.md` and `report.json`.
- `docs/plans/2026-12-09/cfbfastr-epa-adoption.md`: amendment.

## Validation

- [x] The script reproduces the pinned `byplay_epa` and the served snapshot values before comparing rules.
- [x] `ruff check` on the script.
- [x] `uv run pytest tests -q -n 4`: 3428 passed, 36 skipped.
- [x] `mkdocs build --strict`
- [x] `git diff --check`

## Amendments and Blockers

- See [Also for the owner](../../docs/plans/2026-12-09/cfbfastr-epa-adoption.md#also-for-the-owner).

## Handoff Notes

- **Resume at:** the owner's policy decision.
- **Watch out for:** the script reads the Preview lake and needs the gitignored candidate run directory (`--run-dir`).
