# Session: EPA Increment 7, team-game and team-season aggregation

## TL;DR

- **Worked On:** Implemented per-game and cumulative season EPA metrics, additive `cfbfastr_*` registry entries, the `team_game_epa_v1` contract and validator, and the `epa-team` lab stage.
- **Outcome:** Stage `epa-team-2021-55f6aebb8c57` passed every hard check and reconciled to Increment 6 (105,148 retained plays, 18,943 complete possessions, 1,698 team-games, 227 teams). A rerun was byte-identical.
- **Plan Contract:** [`docs/plans/2026-12-09/cfbfastr-epa-adoption.md`](../../docs/plans/2026-12-09/cfbfastr-epa-adoption.md#increment-7-results)
- **Approval / Status:** Approved contract, Increment 7 complete. Not pushed.
- **Blockers:** None.
- **Next:** EPA Increment 8, opponent adjustment.

**tags:** ["epa", "aggregation", "lab", "registry"]

## Work Completed

- `src/cks_picks_cfb/epa/team_metrics.py`, `scripts/research/cfbfastr_epa_team.py`, registry, contract and validator changes, and two new test files.
- Evidence copied to `docs/plans/2026-12-09/cfbfastr-epa-adoption-evidence/team/`; contract results, plans index and roadmap updated.

## Amendments and Blockers

- Separate `CFBFASTR_METRICS` tuple keeps `registry_checksum()` frozen.
- Float columns are validated by `team_game_epa_problems`, since `DatasetSchema` does not declare them.
