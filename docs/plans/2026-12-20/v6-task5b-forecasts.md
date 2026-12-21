# V6 Task 5b: outcome-blind forecasts and Phase F machinery (amendment 23)

- **Status:** amendment 23 registered; forecasts generated and verified; **declaration not built, nothing scored, no ledger look** (ledger holds 13 files). Branch `connor/v6-task5b-forecasts`.
- **Amendment 23** (protocol entry plus `protocol.yaml` mirror, commit `43b81008630d09367df4e6603481c1c9f75d95bf`): only `blend_pa_v5` is registered and controls the blend. `add_plc` and `B_perm` are recorded as ineligible (74 Week 14 `add_plc` row assignments across 20 variants take a Week 15 donor identity; 182 of 446 `B_perm` games, 40.8%, receive a later week's input); their frozen fits are development evidence only and are not forecast. Stack and B are "reported, not adoptable". Population corrected prospectively to 445 (game 401874049 absent from the Week 14 pre-cutoff schedule); amendment 22's 446 is unchanged as history. New protocol.yaml SHA-256 (at that commit): `6f964138c2138441433ff0460288c705ce74b6523bc1179e39fa13135211e4b1`.
- **Interpretation to confirm (Holm for the control):** the control is substituted for the blend in the Holm family (stack and control, each on margin and total), alpha 0.05. Stated in amendment 23.

## Forecasts

Output `~/cfb_ratings_lab_v6/output/phase-f-task5b-forecasts-2026-12-20/run1` (run2 is byte-identical: every file hash equal). Manifest SHA-256 `3340a94f6bb8e1ab4a656f47e6cc1a8f31eecd047e0e42bb1d9898883c951291`; forecast hash `a86fef79a102aadfd8961e6556fc0cebe2f10367f53e4a987204414c63003478`; code commit `29ff6c88f90ad3d2b31e634d2a4cf95a6915d975`. Inputs manifest `696d3845...`, candidate fit manifest `68867e9c...`, control fit manifest `c52287d1...`.

Checks: 445 games covered once (59, 56, 56, 62, 67, 66, 69, 9, 1); all values finite; margin and total identities hold for V5, blend, stack and `blend_pa_v5` (max gap 0.0); no outcome column; no 2026 result or score loaded.

## Machinery

`phase_f_machinery.py`: `p_a` team column and the `blend_pa_v5` forecast; `population_spec()` (445 games, `games_per_week` enforced at forecast and evaluation); control scored through the substituted Holm family and the same gates; `adoption` block (`amendment_16_blocks_adoption`, `blend_adoptable`, stack and B "reported_not_adoptable"); classification `v5_retained_stack_descriptive` for the literal amendment 19 case; declaration records the control-fit manifest and refuses a mismatch. The earlier controls module keeps 446 on purpose: it verifies the pinned final-close schedule against amendment 22's historical record, and the frozen control fits depend on it. `phase_f_inputs.py` keeps amendment 22 counts minus `LATE_SCHEDULED`, which yields 445. Synthetic rehearsal: repeat scoring and wrong authorization refused, `check_declaration` verifies.

## Neutral site and R0

The registered convention is the games-source `neutral_site` flag (R0 and F3 take it from the pinned neutral-site stage for 2015 to 2025: no home role at a neutral game; Operational V5 applies none). W2 uses each week's pre-cutoff schedule `neutral_site`: no missing flags and no difference from the final-close schedule across Weeks 7 to 15 (9 neutral games in the 446). No difference found. R0 for 2026 is verified only against synthetic fixtures.

## Build the declaration (owner approval needed; not run)

```
uv run python -m scripts.research.phase_f_forecasts declare --lab-root ~/cfb_ratings_lab_v6 \
  --forecast-dir ~/cfb_ratings_lab_v6/output/phase-f-task5b-forecasts-2026-12-20/run1 \
  --forecast-manifest-sha256 3340a94f6bb8e1ab4a656f47e6cc1a8f31eecd047e0e42bb1d9898883c951291 \
  --frozen-prefix ratings-lab/v1/frozen-fits/phase-f-a1f91bb95156 \
  --controls-prefix ratings-lab/v1/frozen-fits/phase-f-controls-1a7636a9a9ef \
  --output ~/cfb_ratings_lab_v6/output/phase-f-task5b-forecasts-2026-12-20/declaration.json
```

## Revalidation after the holdout-test fix (supersedes the hashes above)

Three holdout eligibility tests failed on the integrated tree because `scripts/research/phase_f_inputs.py` was an unclassified reader of the score-exceptions pin. The pin reaches only `score_reconciliation_problems`, which returns problem strings and can stop a run but never change a value; the builder only copies the pinned file into a temporary directory. It is now classified `pin_copy`, and a docstring that matched the consumer scan was reworded (no behavior change). That edit changed the module hash in the input manifest, so inputs and forecasts were rebuilt.

- Inputs rebuilt twice (`rebuild-a`, `rebuild-b`): all 18 parquet data hashes identical to `run1`; manifest SHA-256 now `edda1b11ec658686e6850511fb85fcb28e58023a77f253f85c1ad8117a3965af` (only the module hash differs from `696d3845...`).
- Forecasts rerun twice (`rerun-a`, `rerun-b`) from the rebuilt inputs: `game_forecasts.parquet` (`5f9fc3f6...`) and `team_forecasts.parquet` (`a14b4e58...`) identical to `run1`; forecast manifest SHA-256 now `090f2df2d2f731178d67b8e434a42654da07b8b6bd666a6fa2687e4bb299f684`. Use `rerun-a` for the declaration.

```
uv run python -m scripts.research.phase_f_forecasts declare --lab-root ~/cfb_ratings_lab_v6 \
  --forecast-dir ~/cfb_ratings_lab_v6/output/phase-f-task5b-forecasts-2026-12-20/rerun-a \
  --forecast-manifest-sha256 090f2df2d2f731178d67b8e434a42654da07b8b6bd666a6fa2687e4bb299f684 \
  --frozen-prefix ratings-lab/v1/frozen-fits/phase-f-a1f91bb95156 \
  --controls-prefix ratings-lab/v1/frozen-fits/phase-f-controls-1a7636a9a9ef \
  --output ~/cfb_ratings_lab_v6/output/phase-f-task5b-forecasts-2026-12-20/declaration.json
```


## Update 2026-12-21

The declaration command above is superseded: `declare` now also takes `--inputs-manifest-sha256`, `--outcome-manifest-name`, `--finals-uri` and `--finals-sha256`. See the [pre-declaration remediation](../2026-12-21/v6-pre-declaration-remediation.md). Not run; the real declaration is not built.
