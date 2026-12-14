# Session: EPA Increment 8, opponent-adjusted descriptive EPA

## TL;DR

- **Worked On:** Added `adjusted_epa_metric` for EPA/play and EPA/poss and the `epa-adjusted` lab stage (2021, FBS-vs-FBS population, venue from classification IDs and the neutral-site stage).
- **Outcome:** Stage `epa-adjusted-2021-dcad36ba5be4` passed every hard check (732 included, 117 excluded, 18,200 snapshot rows, cohort 130). A rerun was byte-identical.
- **Plan Contract:** [`docs/plans/2026-12-09/cfbfastr-epa-adoption.md`](../../docs/plans/2026-12-09/cfbfastr-epa-adoption.md#increment-8-results)
- **Approval / Status:** Approved contract, Increment 8 complete. Not pushed.
- **Blockers:** None.
- **Next:** EPA Increment 9.

**tags:** ["epa", "adjustment", "lab"]

## Work Completed

- `src/cks_picks_cfb/charts/adjusted_epa.py` (additive), `scripts/research/cfbfastr_epa_adjusted.py`, and three new test files including V5 isolation tests.
- Evidence copied to `docs/plans/2026-12-09/cfbfastr-epa-adoption-evidence/adjusted/`; contract results, plans index and roadmap updated.

## Amendments and Blockers

- Neutral-site table has no week column, so it joins on `(season, game_id)`; the postseason ID file was added as a pin.
- Army–Navy 2021 kept as provider-recorded non-neutral.
