# E2 outcome-blind synthetic supplement: results

- **Status:** Executed 2026-12-19; all 12 acceptance items pass. Advisory evidence only: no gate was changed and no real outcome was read.
- **Contract:** [`e2-synthetic-supplement-contract.md`](e2-synthetic-supplement-contract.md) (commit `a832c16c`, SHA-256 `8f0ea95d24b17ff45796bc91e552a7fa845aa5b7b4ec997f8f97dfebb3e777e0`); design in [`e2-synthetic-supplement-review.md`](e2-synthetic-supplement-review.md) (SHA-256 `bc8d2835…b58b`).
- **Unchanged:** the feasibility contract (SHA-256 `4ab6b973…5c4e`), every completed stage, and the experiment ledger (12 looks before and after). Look 13, Phase F, 2026 data, Production, Neon and pushes were not touched.
- **Scope of the figures:** all numbers are sampling statements about the estimator under the stated synthetic model, with Wilson 95% intervals for probabilities. They are not posterior statements about the real interaction or additive effect. Pooled "level" rows pool every dataset at that injected level (all additive levels and dependence settings in the declared set).

## 1. Execution record

- **Commits:** contract `a832c16c`; implementation `5b4440cb` (three modules and three test files, no existing file edited). Every stage was published at `5b4440cb9f5b` with a clean tree.
- **Declared set:** all 102 scenarios and 35,400 datasets (mandatory blocks R, W, N, H, P: 34,200; optional block L: 1,200, included because the projection allowed it). Declaration SHA-256 `82edc16f…06c6b`, published before any study result.
- **Projection and use:** benchmark 0.3163 CPU-seconds median and 0.3189 p95 per dataset (F plus E plus both oracles); projection 14,135 CPU-seconds (3.93 h) against the 57,600-second ceiling. Actual worker CPU 3.39 CPU-hours (study 3.385 h; wall time 51.9 minutes on 4 workers); peak worker RSS 251 MiB against 3 GiB; threads verified in all 720 batches.

| Stage | Identity | Stage SHA-256 |
|---|---|---|
| benchmark | `e2-feasibility-synthetic-supplement-benchmark-5b4440cb9f5b` | `b1824649dd5387d4c106bd673b00b41f946ae545777ac8df073827a350e3b2b5` |
| declaration | `e2-feasibility-synthetic-supplement-declaration-5b4440cb9f5b` | `3db7bc7d9a27e94beef0f8afd76194df73db487a7aab6e874979be05ef8714d4` |
| study | `e2-feasibility-synthetic-supplement-study-5b4440cb9f5b` | `3eddd4261e637d8b3987140de5c45df29eca21cefcb9aa4ca424096712c07cef` |
| reproduce | `e2-feasibility-synthetic-supplement-reproduce-5b4440cb9f5b` | `f58e58ee2b9462c5edd7987e603d9615a6103e4e0b599a0a9360c0272deec7ce` |
| summary | `e2-feasibility-synthetic-supplement-summary-5b4440cb9f5b` | `9dd9d9bd5c9e6706ee631051e677808e40f7a3550afa8211f2109293b3efd519` |

Work directory (not in the repository): `/Users/connorkitchings/cfb_ratings_lab_v6/work/e2-synthetic-supplement/` (`tables.md` holds every table).

## 2. Acceptance matrix

| # | Criterion | Result |
|---|---|---|
| 1 | every receipt passes | pass (4 receipts, 0 prohibited files opened) |
| 2 | ledger 12 looks before and after | pass (12, 12) |
| 3 | check 1 against the completed study | pass: 40 comparisons, maximum absolute difference 0.0, 0 label mismatches |
| 4 | check 2 byte-identical | pass: 40 of 40 |
| 5 | E's 2022 fold equals F bitwise on every dataset | pass: 35,400 of 35,400 |
| 6 | training column means ≤ 1e-12 and no zero-variance column | pass: maximum 2.6e-15; minimum training SD 0.00636 |
| 7 | calibration E\|ε\| = 9.303 ± 0.005 | pass: all six settings 9.303000 to within 1e-14 |
| 8 | 16 CPU-hours and 3 GiB per worker | pass: 3.39 h, 251 MiB |
| 9 | `verify_currency` finds no stale completed stage | pass |
| 10 | no real outcome file opened | pass |
| 11 | diff touches only supplement modules and tests, `docs/`, `session_logs/` | pass |
| 12 | feasibility contract SHA-256 unchanged | pass |

Pre-run pins also held: structure content `52e58ba5…1767`, `calibration.json` file `f60282ac…44bc`, and the three owner comparators equal the published fold-2022 values at full precision.

## 3. Fitted versus injected RMS (review 3.7 item 1)

Pooled fitted `int − add` RMS, procedure E (F is similar; see section 4). The comparator is 0.15675; the 2022-only comparator is 0.16453.

| Injected interaction RMS (pattern `eq`) | Datasets | Median | p05 – p95 | P(fitted ≤ 0.15675) | P(fitted ≤ 0.25) |
|---|---|---|---|---|---|
| 0 | 9,000 | 0.158 | 0.080 – 0.271 | 49.1% [48.1, 50.1] | 91.2% |
| 0.15 | 5,400 | 0.194 | 0.092 – 0.333 | 30.4% [29.2, 31.6] | 76.3% |
| 0.25 | 5,400 | 0.248 | 0.119 – 0.399 | 13.6% [12.7, 14.5] | 51.2% |
| 0.4 | 2,800 | 0.355 | 0.196 – 0.519 | 1.6% [1.2, 2.1] | 14.0% |
| 0.8 | 2,800 | 0.660 | 0.499 – 0.813 | 0 of 2,800 (upper 0.14%) | 0 |
| 1.5 | 2,800 | 1.216 | 1.049 – 1.380 | 0 of 2,800 (upper 0.14%) | 0 |

- A fitted RMS as small as the observed 0.157 is as typical of a true zero interaction as a coin flip (49%), occurs in about 14% of datasets at a true 0.25, in 1.6% at 0.4 and in none of 2,800 at 0.8 or 1.5. The sparse and mixed-sign patterns at 0.4 give 1.3% to 2.0% under E. Under the fixed fold F, the 0.4 figure is 4.9%.
- The 2022 fold alone (the comparator 0.16453) has the same sampling distribution under F and E by construction.
- Additive layer: P(fitted `add − blend` ≥ 1.2081) is 0 of 13,500 at injected 0, 0.02% at 0.8 (E; 0.20% under F) and 33.6% at 1.2 (E; 33.9% under F). The observed 1.21 is therefore very unlikely if the true additive RMS were 0.8 and typical if it were about 1.2. This is a statement about the estimator, not an estimate of the true effect; additive 1.2 stays a sensitivity scenario.

## 4. F versus E on matched datasets (item 2)

- **Fitted RMS.** E fits a slightly larger interaction adjustment than F at every injected level above 0.25 (mean paired difference +0.019 at 0.4, +0.043 at 0.8, +0.084 at 1.5) and a slightly smaller one at null (−0.007), because later folds train on more rows. Its fitted additive adjustment is smaller at injected 0 and 0.8 and larger at 1.2.
- **Interaction support `S_int`.** E is 0.1 to 2.9 percentage points lower than F: null 0.16% vs 0.29%, 0.4: 5.2% vs 6.8%, 0.8: 32.9% vs 35.8%, 1.5: 73.1% vs 75.8%. F-only versus E-only discordant counts at 0.8 are 153 and 71.
- **Additive support `S_add`.** The two procedures are close: injected 0: 0.04% (E) vs 0.11% (F); 0.8: 20.3% vs 20.9%; 1.2: 56.0% vs 55.2%.
- **Realized gain.** Paired E − F differences are of order 1e-4 to 3e-3 (interaction) and 1e-3 (additive); E's registered interval is slightly wider for interactions (median half-width at 0.8: 0.0160 vs 0.0150).
- **Consequence.** The fixed-fold simulation of the completed study was a reasonable, slightly optimistic proxy for the expanding window for interaction support and a fair one for additive support. The Option B disclosure should quote E.

## 5. Power and disposition (item 3, separate for each hypothesis)

`H_int` (E; pooled `eq` levels). Expected conditional-oracle gain `Θ` is the mean of `θ_rep`.

| Injected RMS | `Θ` (gain over `add`) | `S_int` | g ≥ δ | L > δ | R < δ | L ≤ δ ≤ R | `U` |
|---|---|---|---|---|---|---|---|
| 0 | −0.0011 | 0.16% | 0 | 0 | 100% | 0 | 28.9% |
| 0.15 | — | 0.48% | 0 | 0 | 100% | 0 | 30.3% |
| 0.25 | — | 1.6% | 0 | 0 | 99.98% | 0.02% | 30.1% |
| 0.4 | — | 5.2% | 0 | 0 | 99.1% | 0.9% | 25.5% |
| 0.8 | 0.0204 | 32.9% | 13.8% | 0.4% | 25.8% | 73.8% | 42.2% |
| 1.5 | 0.0736 | 73.1% | 99.8% | 82.1% | 0 | 17.9% | 73.1% |

- A true interaction RMS of 0.8 has an expected gain of about 0.020, which is below δ = 0.03. The registered "Above" classification (L > δ) therefore needs an injected RMS of roughly 1 or more; at 0.8 the mass is in "unresolved" (73.8%) and "Below" (25.8%).
- Sparse and mixed-sign patterns at 0.8 give `S_int` of 27.7% to 35.5% (E) against 32.9% for `eq`; at 1.5, 64.5% to 80.8%. I2-only and I3-only are the hardest directions (I3-only at 1.5 is lowest).
- Under null, the nominal Holm family-wise rejection rate of a true null is 0.43% (E) and 0.72% (F); it stays below 0.9% in every level.

`H_add` (E).

| Injected additive RMS | `Θ` | `S_add` | g ≥ δ | L > δ | R < δ | L ≤ δ ≤ R |
|---|---|---|---|---|---|---|
| 0 | −0.0033 | 0.04% | 0 | 0 | 99.99% | 0.01% |
| 0.8 | 0.0182 | 20.3% | 13.6% | 0.17% | 26.4% | 73.4% |
| 1.2 (sensitivity) | 0.0468 | 56.0% | 84.6% | 23.5% | 0.28% | 76.2% |

Even at additive 1.2 the registered interval clears δ in only 23.5% of datasets, because the half-width (median 0.028) is comparable to the margin between `Θ` and δ.

## 6. Gate decomposition (item 3)

Cumulative order: lower bound → Holm → placebo → seasonal stability → early-week stability. Stability is the product of the seasonal condition (no season worse than −0.10 on team, margin and total) and the early-week condition (weeks ≤ 4 not worse); the recorded stability flag equals their conjunction on every dataset (0 mismatches).

- **Seasonal stability is almost never binding** (individual pass 99.9% or higher for `H_int`; 97% to 98% for `H_add`).
- **Early-week stability is the binding gate once the effect is detectable.** `H_int` at 0.8 (E): lower bound 69.9%, Holm 61.3%, placebo 74.5%, early-week 47.6%; cumulative all-five 32.9%. At 1.5: early-week 73.9% against about 99.8% for each of the others. Sole-failing-gate rates at 1.5 are 25.9% early-week, 0.5% seasonal, 0.07% Holm and 0% for lower bound and placebo. `H_add` at 0.8: early-week 45.3%, sole-failing 14.4%; at 1.2: early-week 65.4%, sole-failing 24.4%.
- Under null the early-week gate passes 15.7% (`H_int`) and 12% (`H_add`), so it also screens out null fits; at larger effects it is the sole failing gate for 28% (0.8) and 26% (1.5) of `H_int` datasets and 14% to 24% of `H_add` datasets.
- The injected signal and the fitted adjustment are not concentrated in early weeks by construction; the outcome-free mechanism diagnostics (share of injected signal variance and of fitted adjustment variance in weeks ≤ 4, input-state mix by week) are in the summary stage `summary.json` under `mechanism` and in `tables.md` section 4.

## 7. Conditional versus unconditional performance (item 6)

- **Conditional oracle** (coverage of `θ_rep`, the expected gain of the replicate's frozen forecasts): the registered interval covers 93.3% to 94.6% for `H_int` and `H_add` in both procedures, with bias of order 1e-4 or less. The registered interval is therefore calibrated as an interval for the realized fit's gain.
- **Unconditional rolling** (coverage of `Θ`, the scenario-level mean over refits): for E, `H_int` coverage is 94.9% at 0, 92.6% at 0.8 and 92.5% at 1.5; `H_add` is 94.0%, 92.6% and 90.5% at 0, 0.8 and 1.2. For F the null coverage is lower (89.3% for `H_int`, 86.3% for `H_add`), because the fixed fold's gain varies across fits. Bias of `ĝ` against `Θ` is within Monte Carlo error everywhere. The two tables are never interchangeable.
- The decision-interval half-width of `H_int` (E, pooled over `eq` levels) has medians 0.0039 (null), 0.0087 (0.4), 0.0160 (0.8) and 0.0296 (1.5); of `H_add`, see `tables.md` section 5.

## 8. Look 13 recommendation (advisory)

The owner decided that the look 13 execution contract waits for these results. Findings relevant to it:

1. The completed fixed-fold study was a fair proxy. E has slightly less interaction power (about 3 points at 0.8) and equal additive power. Quote the E figures in the revised power disclosure.
2. For `H_int`, look 13 can plausibly establish a registered "Above" only if the true interaction RMS is about 1 or more; at 0.8 the expected gain (0.020) is below δ, and at 0.4 or less the expected outcomes are "Below" or "Close" (about 99% below δ). A small fitted RMS such as 0.157 is typical of true values from 0 to about 0.25 (13% to 49%) and unusual at 0.4 (1.6%) and above.
3. For `H_add`, an "Above δ" result needs a true additive effect larger than 0.8 (about 0.2% of datasets at 0.8; 23.5% at 1.2). The observed fitted 1.21 is consistent with a true additive RMS near 1.2 and very unlikely under 0.8 (sampling statement only).
4. The early-week stability condition, not the seasonal condition, is the gate that most often stops an otherwise supported hypothesis. Any change to it would need a dated owner amendment before look 13 and would not be a supplement result; it is flagged here, not recommended.
5. **Recommendation:** Option B stands. Revise the look 13 execution contract to carry these figures as pre-declared diagnostics (E power table, weak-effect expectations, additive 1.2 as a sensitivity scenario, gate decomposition), with δ, `τ_M`, `τ_I`, the Holm family, placebo mechanics, stability rules and Amendment 16 unchanged. The cost remains one of a finite number of ledger looks, with an expected interaction outcome of "Close" or "Below".

## 9. Limits

- Synthetic outcomes replace every 2018 to 2025 target; the signal is linear in the oracle-standardized inputs and the noise follows the calibrated D1 to D3 and Gaussian or Laplace families. Real residuals may differ.
- Pooled level rows average over additive level and dependence setting within the declared set; per-scenario tables are in `scenario_summary.json` of the summary stage.
- Interval-width and `Θ` figures in section 5 and 7 use pooled medians or means; scenario-level ranges are in the stage.

## Correction (2026-12-20): which procedure answers which question

Owner interpretation: the observed fitted adjustments 0.157 and 1.21 came from the fixed-fold procedure F, so comparisons against them use F; prospective look 13 power, gate behavior and dispositions use the expanding-window procedure E. Section 3 above quotes E for those comparisons; the F values are below. No number in this document is edited.

| Injected interaction RMS (`eq`) | P(fitted ≤ 0.15675), F | P(2022 fold ≤ 0.16453), F and E |
|---|---|---|
| 0 | 45.7% | 47.4% |
| 0.15 | 32.7% | 33.7% |
| 0.25 | 19.2% | 19.5% |
| 0.4 | 4.9% | 4.9% |
| 0.8 and 1.5 | 0 of 2,800 | 0 of 2,800 |

For the sparse and mixed-sign patterns at 0.4 the F figures are 3.2% (I1), 4.0% (I2), 5.2% (I3) and 6.2% (mix). For the additive layer under F, P(fitted `add − blend` ≥ 1.2081) is 0 of 13,500 at injected 0, 0.20% at 0.8 and 33.9% at 1.2. Prospective power for look 13 (sections 4 to 8) stays on E.
