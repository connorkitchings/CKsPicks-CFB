# Session: V6 Task 5b inputs and forecasts (reconstructed after the fact)

## TL;DR

- **Worked On:** Built the outcome-blind 2026 pregame inputs, registered amendment 23, extended the Phase F machinery, generated the 445-game forecasts and revalidated hashes after a holdout-test fix.
- **Outcome:** Forecast data hashes `5f9fc3f6…` (game) and `a14b4e58…` (team) reproduced twice; inputs manifest `edda1b11ec658686e6850511fb85fcb28e58023a77f253f85c1ad8117a3965af`; forecast manifest `090f2df2d2f731178d67b8e434a42654da07b8b6bd666a6fa2687e4bb299f684`. No declaration built, nothing scored, ledger at 13 entries.
- **Plan Contract:** [`docs/plans/2026-12-20/v6-task5b-forecasts.md`](../../docs/plans/2026-12-20/v6-task5b-forecasts.md)
- **Approval / Status:** Merged to local `dev` (`bca50bf3`, `eb9a7701`, `f166c10d`); not pushed.
- **Next:** The 2026-12-21 readiness review and remediation ([contract](../../docs/plans/2026-12-21/v6-pre-declaration-remediation.md)).

**tags:** ["research", "phase-f", "forecasts", "v6"]

> **Written after the fact.** This session produced no log at the time. It was reconstructed on 2026-12-21 from commits `1ea332d9` (inputs builder), `0ddb95a7` (game scheduled after the Week 14 cutoff excluded), `43b81008` (amendment 23), `29ff6c88` (control and amendment 23 rules in the machinery), `5a469feb` (forecasts note), `eb9a7701` (pin-copy classification) and `f166c10d` (results and revalidated hashes) and the note `v6-task5b-forecasts.md`.

## What was done

- `phase_f_inputs.py` builds the pregame inputs per week from pinned sources; no outcome column exists in the files.
- Amendment 23 registered before any 2026 forecast: only `blend_pa_v5` controls the blend; `add_plc` and `B_perm` ineligible; stack and B "reported, not adoptable"; population corrected to 445 (game 401874049 absent from the Week 14 pre-cutoff schedule).
- Machinery: `p_a` team column, `blend_pa_v5` forecast, `population_spec()` (445 games), control through the substituted Holm family, adoption block, declaration records the control-fit manifest.
- Forecasts generated twice, byte-identical.
- Holdout eligibility tests failed on the integrated tree because `phase_f_inputs.py` was an unclassified reader of the score-exceptions pin; it was classified `pin_copy` and a docstring reworded. That changed the module hash, so inputs and forecasts were rebuilt; all 18 input data hashes and both forecast data hashes matched, only the manifest hashes changed.

## Open items it handed on

The declaration command (not run), and the pre-declaration gaps found by the 2026-12-21 readiness review.
