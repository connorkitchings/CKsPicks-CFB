# E2 outcome-blind synthetic supplement: execution contract

- **Status:** Implemented 2026-12-19 (implementation commit `5b4440cb`; [results](e2-synthetic-supplement-results.md)); approved by the owner 2026-12-19. Authorized implementation and execution of the supplement defined below, and nothing else. Look 13, Phase F, real headline outcomes, 2026 data, Production or Neon changes and pushes are not authorized. The experiment ledger stays at 12 looks. The feasibility contract SHA-256 stays `4ab6b9736063e437052d46e44f1aad4674c99c72fca05b5cbd3aeef0ef1c5c4e`.
- **Date:** 2026-12-19

## Design

The design is incorporated by reference from [`e2-synthetic-supplement-review.md`](e2-synthetic-supplement-review.md) at commit `666dd778` (SHA-256 `bc8d28350f8f6ef9b906faa0ac497e797e10a928397997b1f18996bb1c29b58b`), sections 3.1 to 3.8. Where this contract is more specific, it governs. Owner decisions of 2026-12-19:

1. The ceiling is 16 CPU-hours over benchmark, study, oracle and both reproducibility checks, with 4 workers and 3 GiB per worker.
2. Optional block L joins in its declared order whenever the projection allows it.
3. The look 13 execution contract waits for these results.
4. The full-precision fitted-RMS comparators are `int − add` pooled `0.15675161880559177`, 2022 only `0.16452715901134873`, and `add − blend` pooled `1.2080871980532188`. The pre-run step verifies them against the published fold-2022 stage `prediction_differences.json`.

## Content

### Modules (new files only)

| Module | Role |
|---|---|
| `scripts/research/e2_supplement_worker.py` | Scenarios, signal table, expanding-window fit, per-dataset simulation, batch worker. Imports `e2_synthetic_worker` as `core`, plus `e2_layer` and `e2_decisions`, read-only. |
| `scripts/research/e2_supplement.py` | Orchestrator and CLI: `prepare`, `benchmark`, `declare`, `run`, `reproduce`, `summarize`. |
| `scripts/research/e2_supplement_analysis.py` | Pure analysis functions and Markdown rendering. |
| `tests/research/test_e2_supplement_worker.py`, `test_e2_supplement.py`, `test_e2_supplement_analysis.py` | Behavior tests. |

No existing `e2_*` module, `e2_feasibility.py` or test is edited, so no completed stage becomes stale. Gemini's paths (`src/cks_picks_cfb/season/archive/`, `tests/test_season_archive_local.py`, `tests/season_archive_fixtures.py`, `.worktrees/n1a-local-release-archive`) are untouched.

### Procedures

- **F** (fixed fold): `core.fit_predictions` unchanged, trained on 2018, 2019 and 2021.
- **E** (expanding window): for each headline season S, fit `add`, `int`, 20 `int_plc` and 20 `add_plc` arms with `e2_layer.fit_fold` on the synthetic residuals `y − blend` of the rows with season in 2018, 2019, 2021 or a headline season below S. Each fit predicts all headline rows and the rows of season S are kept, so the 2022 fold is bitwise equal to F. The four folds are concatenated in headline row order.
- Both run on the same synthetic outcome vector, are evaluated by `e2_decisions.evaluate` with the shared index, and have separate oracles that use identical seed parts and so share random numbers.

### Scenarios and seeds

Interaction directions: `eq` is exactly `core.U_INTERACTION`; `I1`, `I2` and `I3` are unit vectors; `mix` is (+1, −1, +1)/√3. Scenario id: `int{I:g}-add{A:g}-{D}-{E}-{pattern}`. The signal coefficient `c` is `target / RMS(basis over the 5,996 headline rows)`; interaction targets 0, 0.15, 0.25, 0.4, 0.8, 1.5 and additive targets 0, 0.8, 1.2. The `eq` coefficients and the 0 and 0.8 additive coefficients must equal the keys of `calibration.json` exactly. Noise multipliers are the calibration's, unchanged. The seed is `SHA-256(20260928 | "supplement|" + id | replicate)`; the benchmark uses the key `supplement-benchmark|<id>`; historical reproduction uses the original keys.

| Block | Scenarios | Datasets |
|---|---|---|
| R | interaction {0, 0.4, 0.8, 1.5} × additive {0, 0.8} × D1–D3 × Gaussian, `eq`; 1,000 at interaction 0, else 300 | 11,400 |
| W | interaction {0.15, 0.25} × additive {0, 0.8, 1.2} × D1–D3 × {Gaussian, Laplace}, `eq`; 300 | 10,800 |
| N | interaction 0 × additive 1.2 × D1–D3 × {Gaussian, Laplace}; 500 | 3,000 |
| H | interaction {0.4, 0.8, 1.5} × additive 1.2 × {D2, D3} × Gaussian, `eq`; 300 | 1,800 |
| P | pattern {I1, I2, I3, mix} × interaction {0.4, 0.8, 1.5} × additive {0, 1.2} × D2 × Gaussian; 300 | 7,200 |
| L (optional) | interaction 0.8, 0.4, 1.5; additive 0.8 then 0; D3 × Laplace, `eq`; 200 | 1,200 |

The declared order is R, W, N, H, P, then L. Within a block the factors are nested in the order listed, outermost first. The mandatory set (R to P) is 34,200 datasets and must fit the projection or the run stops.

### Record schema

Every record has `synthetic: true`. Replicate record: `{synthetic, scenario, block, replicate, seed, F, E}`. Each procedure holds the compact decision record (`core._compact`), `stability_detail` (for `H_int`, `H_add` and `U`, for each of team, margin and total: `seasonal` pass, `early` pass, `min_season_gain`, `early_gain`), `fitted_rms` (`int_add` and `add_blend`, pooled and per season), `early_share` (share of Σd² in weeks ≤ 4) and `folds` (`n_train`, `σ̂²`, maximum |training column mean| and minimum training SD over the 42 fits). E also holds `fold_2022_equals_F`. Oracle record: `{synthetic, scenario, block, replicate, F, E}` with `core.oracle_gains` output (100 draws).

### Execution

- **Work directory** (durable, outside the repository because `e2.preflight` needs a clean tree): `/Users/connorkitchings/cfb_ratings_lab_v6/work/e2-synthetic-supplement/`. Every command takes `--lab-root /Users/connorkitchings/cfb_ratings_lab_v6`.
- **Stages** (identity `e2-feasibility-synthetic-supplement-<name>-<commit12>`, allowlist B): `supplement-benchmark`, `supplement-declaration`, `supplement-study`, `supplement-reproduce`, `supplement-summary`.
- **Pre-run checks:** the contract and rule pins and the ledger at 12; the structure content SHA-256 `52e58ba5…1767`; the `calibration.json` file SHA-256 `f60282ac…44bc`; the three comparators at full precision.
- **Benchmark:** 10 datasets of null Gaussian D3 `eq`, F and E, on 4 workers.
- **Declaration:** projection = benchmark CPU + (declared datasets + 40) × p95 × 1.25 ≤ 57,600 s, created once and published before any study result.
- **Run:** batches of 50 under `BudgetGuard(16 h, 3 GiB)`; a restart skips finished batches.
- **Check 1:** the four original reproducibility scenarios × replicates 1–5, F only, original seed keys, against the published study stage: identical labels and numbers within 1e-12.
- **Check 2:** R `int0-add0-D1-gaussian-eq`, W `int0.25-add0.8-D2-gaussian-eq`, P `int0.8-add0-D2-gaussian-mix` and N `int0-add1.2-D3-laplace-eq`, replicates 1–5, rerun in separate worker processes: byte-identical to the study records.
- **Analysis:** review section 3.7 items 1 to 6; summary stage `supplement-summary` with `summary.json`, `scenario_summary.json` and `receipt.json` (the acceptance matrix).

### Acceptance matrix (none relaxable)

1. Every receipt passes.
2. Ledger holds 12 looks before and after.
3. Check 1 within 1e-12 with identical labels.
4. Check 2 byte-identical.
5. E's 2022 fold equals F bitwise on every dataset.
6. Every fold fit has |training column mean| ≤ 1e-12 and no zero-variance column.
7. Calibration E|ε| = 9.303 ± 0.005 for each setting.
8. The declared set completes within 16 CPU-hours and 3 GiB per worker.
9. `verify_currency` reports no stale completed stage.
10. No real outcome file opened (receipt).
11. The diff touches only new supplement modules and tests, `docs/` and `session_logs/`.
12. The feasibility contract SHA-256 is unchanged.

A stop is classified as an implementation defect (fix, new commit, rerun the same specification from the benchmark) or a genuine finding (stop and report).

## Index

Listed in [`docs/plans/index.md`](../index.md) under Current Execution.
