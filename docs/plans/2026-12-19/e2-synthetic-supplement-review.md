# E2 outcome-blind synthetic supplement: planning review

- **Status:** Draft, owner review pending; no execution authorized.
- **Scope of this document:** documentation only. It audits the completed synthetic study, corrects earlier interpretation, proposes a supplemental outcome-blind simulation design and restates the look 13 decision memo. Nothing here authorizes supplement implementation or execution, real candidate fits, any real headline outcome access, look 13 or any other ledger look, Phase F, 2026 data, Production or Neon changes, or a push.
- **Unchanged:** the [E2 feasibility contract, revision 2](e2-feasibility-contract.md) (SHA-256 `4ab6b9736063e437052d46e44f1aad4674c99c72fca05b5cbd3aeef0ef1c5c4e`), every module, every published stage and the experiment ledger (12 looks, re-read for this review).
- **Context:** the owner accepted the completed [E2 feasibility results](e2-feasibility-results.md) as research evidence, chose Option B (revise the prospective look 13 execution contract while preserving the frozen hypotheses and safeguards) and approved this planning review. The owner independently recalculated statistics from the published `replicates.json` and `oracle.json` (19,200 datasets, no new experiment); this review reproduced them read-only from the same records and they agree. Where a figure below differs from a number in the planning draft, the figure below is the reproduced one and the difference is listed in section 2.

## 1. Interpretation corrections

The same correction is appended, dated, to the feasibility results document. No historical number there is edited.

- **Ratio.** The observed fitted `int − add` RMS 0.157 points per team score is 4.8 to 6.0 times smaller than the illustrative 0.75 to 0.94 behind the δ justification (0.75 / 0.157 = 4.78; 0.94 / 0.157 = 5.99). The "23 to 36" in the closing memo is the ratio of squares, which is the ratio of implied MAE gains under the approximation gain ≈ `f(0)·E[d²]`. The memo attached 23 to 36 to the RMS; that attachment is corrected.
- **Four separate quantities** that the closing memo ran together:
  1. the fitted prediction-adjustment magnitude (observed: 0.157 for the interaction, 1.21 for the additive layer);
  2. the true underlying magnitude of the effect (unknown);
  3. the expected incremental predictive improvement (a function of the true magnitude and of the estimator);
  4. the observed predictive improvement (unavailable: it needs 2022 to 2025 outcomes, which only look 13 may read).
- **A small fitted RMS is not direct evidence that the true interaction is negligible.** The fitted coefficients are shrunk and noisy. Ridge with `τ_I = 0.25`, `σ̂² = 145.24` and 4,398 training rows shrinks each interaction coefficient `γ` by about 4,398 / (4,398 + 145.24 / 0.25²) ≈ 0.65, and each coefficient's standard error is about 12.05 / √4,398 ≈ 0.18. The fitted `γ = (0.064, 0.129, −0.016)` are therefore within noise of zero, and equally within noise of moderate true values.
- **Additive layer.** The fitted RMS 1.21 shows the layer moves forecasts, and in-sample structure exists (`fit_r2` 1.3% against about 0.1% expected under no signal). Forecast movement and in-sample structure are not out-of-sample predictive improvement, which is unobserved.
- **Interval-width correction.** The closing memo's "interval half-width about 0.002 / 0.004" came from the oracle's `interval_half_width_se` field, which is on a standard-error scale, not from the registered decision interval. It is withdrawn. The assertion that an additive gain of about 0.035 would establish improvement above δ = 0.03 is unsupported and removed. Registered decision-interval half-widths are in section 2.

## 2. Audit of the completed synthetic study (read-only, reproduced)

### 2.1 Temporal design

Verified in `scripts/research/e2_synthetic_worker.py`: `fit_predictions` (line 449) fits `add`, `int` and all 40 placebo arms **once** on `s.x_train`, the 2018, 2019 and 2021 seasons (`SEASONS_TRAIN`, line 64), and predicts every 2022 to 2025 row with those single-fold coefficients. `simulate_dataset` (line 552) draws one outcome vector, fits once, evaluates once and runs the oracle on the 5,996 headline rows.

The study therefore simulates a **fixed 2022 fold applied to 2022 to 2025**, which is the scope written in contract §2. It does not simulate the expanding window of contract §5 (2022: 2018, 2019, 2021; 2023: plus 2022; 2024: plus 2023; 2025: plus 2024; each fold with its own standardization, `m_k`, `σ̂²`, shrinkage and coefficients). Its results remain valid for the procedure it simulated. Later folds in look 13 would train on up to six seasons (about 8,900 rows), so estimation noise there differs from what the study simulated. The supplement proposed below uses new modules only, so no completed stage's dependency hash changes.

### 2.2 Reproduced figures

Everything below is computed from the published `replicates.json` and `oracle.json` of the synthetic study stage `e2-feasibility-synthetic-study-5287e26795b7`; nothing was rerun. The fitted RMS of a dataset is `sqrt(mean_d2)` from its oracle record, taken over the 5,996 headline rows pooled across 2022 to 2025. "Pooled" means every dataset at the stated injected level (additive × dependence × error scenarios), with the dataset counts given.

**Registered decision-interval half-width** `(R − L)/2` of `H_int`, pooled over datasets at each injected interaction RMS (12,000 datasets at 0; 2,400 at each other level):

| Injected interaction RMS | min | p05 | p25 | median | p75 | p95 | max |
|---|---|---|---|---|---|---|---|
| 0 | 0.0001 | 0.0016 | 0.0029 | 0.0041 | 0.0054 | 0.0077 | 0.0129 |
| 0.4 | 0.0010 | 0.0039 | 0.0063 | 0.0080 | 0.0100 | 0.0128 | 0.0198 |
| 0.8 | 0.0062 | 0.0101 | 0.0126 | 0.0147 | 0.0169 | 0.0207 | 0.0260 |
| 1.5 | 0.0155 | 0.0214 | 0.0249 | 0.0273 | 0.0300 | 0.0341 | 0.0426 |

Half-width of `H_add`, pooled at each injected additive RMS (9,600 datasets each): additive 0 has median 0.0080 (min 0.0012, p05 0.0040, p25 0.0062, p75 0.0100, p95 0.0133, max 0.0223); additive 0.8 has median 0.0196 (min 0.0059, p05 0.0132, p25 0.0169, p75 0.0224, p95 0.0268, max 0.0384). Over the 48 scenarios the scenario-median `H_int` half-width ranges from 0.0039 to 0.0282 (scenario-level quantiles: p05 0.0040, p25 0.0068, median 0.0113, p75 0.0181, p95 0.0276); the scenario-median `H_add` half-width ranges from 0.0074 to 0.0207 (median 0.0140).

**Fitted interaction RMS and its relation to the injected RMS.** Distribution of the pooled fitted `int − add` RMS (points per team score):

| Injected interaction RMS | min | p05 | p25 | median | p75 | p95 | max | Datasets with fitted RMS ≤ 0.157 | Wilson 95% |
|---|---|---|---|---|---|---|---|---|---|
| 0 | 0.004 | 0.064 | 0.119 | 0.166 | 0.220 | 0.305 | 0.526 | 5,405 of 12,000 (45.04%) | 44.2% to 45.9% |
| 0.4 | 0.045 | 0.161 | 0.257 | 0.329 | 0.403 | 0.521 | 0.715 | 109 of 2,400 (4.54%) | 3.78% to 5.45% |
| 0.8 | 0.265 | 0.422 | 0.530 | 0.607 | 0.686 | 0.805 | 1.019 | 0 of 2,400 | 0% to 0.16% |
| 1.5 | 0.645 | 0.917 | 1.033 | 1.115 | 1.196 | 1.299 | 1.514 | 0 of 2,400 | 0% to 0.16% |

Zero observed events do not establish probability zero. These are sampling statements about the estimator under a specified synthetic model, **not** posterior probabilities about the real interaction.

**Fitted additive RMS.** With injected additive RMS 0.8 (9,600 datasets): min 0.243, p05 0.554, p25 0.699, median 0.799, p75 0.901, p95 1.046, max 1.360; 26 datasets (0.27%) are at or above 1.21. The observed 1.21 is unusually large under the modeled additive-0.8 scenarios, but it is not above every simulated adjustment and does not establish that the true additive effect exceeds 0.8. Additive 1.2 is a **sensitivity scenario, not an estimate** of the unknown true effect. (With injected additive 0 the fitted RMS has median 0.323 and p95 0.518.)

**Gate decomposition from existing records** (pooled Gaussian and Laplace; `H_int` support conditions as stored; cumulative in the order lower bound → Holm → placebo → stability):

| Injected interaction RMS | Datasets | Individual pass: lower bound / Holm / placebo / stability | Cumulative: lower bound / + Holm / + placebo / + stability | `S_int` |
|---|---|---|---|---|
| 0 | 12,000 | 0.011 / 0.006 / 0.076 / 0.172 | 0.011 / 0.006 / 0.006 / 0.0025 | 0.25% |
| 0.4 | 2,400 | 0.236 / 0.175 / 0.352 / 0.322 | 0.236 / 0.173 / 0.173 / 0.082 | 8.2% |
| 0.8 | 2,400 | 0.795 / 0.719 / 0.836 / 0.525 | 0.795 / 0.719 / 0.719 / 0.409 | 40.9% |
| 1.5 | 2,400 | 0.999 / 0.998 / 1.000 / 0.785 | 0.999 / 0.998 / 0.998 / 0.785 | 78.5% |

At 0.8 and 1.5 the stability condition is the binding gate. The stored record merges season and early-week stability into one flag, so the supplement stores them separately. The planning draft quoted a few of these cells one hundredth different (Holm 0.71 and cumulative 0.40 at 0.8; placebo 0.36 and stability 0.33 at 0.4; stability 0.78 at 1.5); the table above, computed to four decimals, replaces them.

**Four kinds of uncertainty are kept apart in every table of the supplement:** (a) the registered decision interval for a dataset (its width varies by scenario and by dataset); (b) Monte Carlo uncertainty of each replicate's oracle estimate `θ̂_rep` (from the 100 oracle draws); (c) Monte Carlo uncertainty of estimated simulation rates (Wilson intervals and `SD/√n`); (d) variation of decision-interval widths across scenarios. Oracle Monte Carlo precision is never used as a substitute for the registered decision interval.

## 3. Proposed outcome-blind synthetic supplement (design, not authorized)

**Purpose.** (a) Simulate the intended expanding-window look 13 procedure; (b) compare it with the fixed-fold procedure on matched datasets; (c) add weak, sparse, mixed-sign and larger-additive scenarios; (d) report fitted RMS conditional on injected RMS; (e) decompose advancement probability by gate. The supplement is advisory and never a gate. It performs no real candidate refit, feature selection, coefficient tuning or threshold selection.

**Boundaries.** Real pregame structure only (the published measurements and derangement stages and the blend forecasts, read through the selective stage reader). **Every outcome for 2018 to 2025 is synthetic**, including the 2018, 2019 and 2021 training targets and the 2022 to 2024 targets that later folds train on. The receipt asserts that no real outcome file was opened and no real target loader was called. Allowlist B, stage prefix `e2-feasibility-synthetic-supplement-*`, every record `synthetic: true`.

### 3.1 Procedures, on the same synthetic outcome vector and seeds

- **F (fixed fold):** the completed study's procedure.
- **E (expanding window):** for each fold season `S` in {2022, 2023, 2024, 2025}, fit `add`, `int`, the 20 `int_plc` and the 20 `add_plc` arms on the synthetic residuals of that fold's training seasons with `e2_layer.fit_fold`, using the fold's own `fit_params` standardization, `m_k`, `σ̂²` and ridge; predict only season `S`; concatenate the four folds; evaluate with `e2_decisions.evaluate` (shared index matrix, 2,000 resamples, seed 20260928, Holm family {`H_int`, `H_add`}). E's 2022 fold equals F's 2022-row predictions bitwise (same training set); this is checked on every dataset at no extra cost.

### 3.2 Estimands

- **Conditional oracle (retained).** For each replicate, 100 fresh synthetic evaluation outcome sets are drawn on the headline rows and scored against that replicate's frozen fitted forecasts. `θ_rep` is the expected gain of those fixed forecasts, so coverage of `θ_rep` by the registered interval measures interval calibration conditional on the realized fit. For E this does **not** regenerate the rolling forecasting process: earlier headline outcomes feed later folds' fits, and drawing fresh evaluation outcomes without refitting leaves those fits fixed.
- **Unconditional performance of the complete rolling procedure (added).** Across independent synthetic datasets in which the whole E procedure is refitted, report the distribution of realized `ĝ`, its mean, the scenario-level expected gain `Θ` (the mean of `θ_rep` over datasets), the bias of `ĝ` against `Θ`, the coverage rate of `Θ` by the registered intervals, rejection and disposition rates, and interval-width distributions. Conditional oracle coverage and unconditional rolling performance are reported in separate tables and never conflated. No real headline outcome is introduced.

### 3.3 Signal and noise

Same oracle standardization over all 2018 to 2025 rows, with the scale `c` set so the RMS over the 5,996 headline rows equals the target; same calibrated noise multipliers (the completed study's `calibration.json`, hash recorded); same dependence settings D1 to D3 and Gaussian and Laplace error families; supplement seeds SHA-256(`20260928`, "supplement", scenario, replicate). Interaction directions `u_I`: equal `(1,1,1)/√3` (reference), sparse `I1`-only, `I2`-only, `I3`-only, and mixed-sign `(+1,−1,+1)/√3`. Additive RMS in {0, 0.8, 1.2}, with `u_M` unchanged.

### 3.4 Scenario blocks (frozen; every dataset is run under both F and E)

| Block | Scenarios | Datasets |
|---|---|---|
| R reference | interaction {0, 0.4, 0.8, 1.5} × additive {0, 0.8} × D1–D3 × Gaussian = 24 (6 null at 1,000; 18 non-null at 300) | 11,400 |
| W weak interaction | interaction {0.15, 0.25} × additive {0, 0.8, 1.2} × D1–D3 × {Gaussian, Laplace} = 36 at 300 | 10,800 |
| N additive-only null | interaction 0 × additive 1.2 × D1–D3 × {Gaussian, Laplace} = 6 at 500 | 3,000 |
| H large additive | interaction {0.4, 0.8, 1.5} × additive 1.2 × D2, D3 × Gaussian = 6 at 300 | 1,800 |
| P patterns | {I1-only, I2-only, I3-only, mixed} × interaction {0.4, 0.8, 1.5} × additive {0, 1.2} × D2 × Gaussian = 24 at 300 | 7,200 |
| L Laplace (optional) | interaction {0.4, 0.8, 1.5} × additive {0, 0.8} × D3 × Laplace = 6 at 200, added in the fixed order 0.8, 0.4, 1.5 and then additive 0.8, 0 | 1,200 |

Mandatory: 34,200 datasets (blocks R, W, N, H, P). Optional: 1,200 (block L).

### 3.5 One non-overlapping reproducibility schedule

The checks use disjoint seed families and are all counted in the budget:

1. **Historical reproduction (original seeds, F only).** The completed study's four reproducibility scenarios (null Gaussian D1; null Laplace D3; interaction 0.8, additive 0, Gaussian D3; additive 0.8, interaction 0, Gaussian D2), replicates 1 to 5 (20 datasets), run through the supplement's F code path with the **original seed keys** and compared with the published `replicates.json` and `oracle.json`: identical decision labels and all numbers within 1e-12. This validates the new F path against the completed study.
2. **Supplement determinism (supplement seeds, F and E).** One scenario each from blocks R (null Gaussian D1), W, P and N, replicates 1 to 5 (20 datasets), rerun in a separate process; byte-identical records required.
3. **In-run consistency (no extra cost).** E's 2022 fold equals F bitwise on every dataset; training column means |·| ≤ 1e-12, a zero-variance check and the per-fold `σ̂²` are recorded on every dataset.

The first 20 datasets of each reference scenario are not separately rerun.

### 3.6 Computational limits

Ceiling **16 CPU-hours** over the benchmark, the study, the oracle and both reproducibility runs; 4 workers; 3 GiB per worker; thread variables set to 1 before numpy is imported and verified with `threadpoolctl`; an immutable pre-run declaration is published before any result. Projection = benchmark cost + (declared datasets + 40 reproducibility datasets) × p95 per-dataset cost × 1.25 ≤ 16 CPU-hours, with every rerun counted at full F plus E cost. The benchmark is 10 datasets of a null Gaussian D3 scenario end to end on 4 workers.

Planning estimate: the completed study measured 0.116 CPU-seconds per dataset (p95 0.150) for F with the oracle; E adds about four times the fits, so the planning figure is about 0.6 CPU-seconds per dataset. Then (34,200 + 40) × 0.6 s × 1.25 ≈ 25,700 s ≈ **7.1 CPU-hours** for the mandatory set, and (35,400 + 40) × 0.6 s × 1.25 ≈ **7.4 CPU-hours** with block L. The real figure comes from the benchmark and replaces this estimate. The mandatory set must fit, or the run stops and returns to the owner; optional scenarios are added in the fixed order while the projection stays within the ceiling. No scenario is dropped mid-run; reaching 16 CPU-hours is a stop.

### 3.7 Frozen analysis outputs

Wilson 95% for probabilities; mean ± Monte Carlo SE with normal intervals for continuous quantities.

1. **Fitted versus injected RMS.** For each procedure, the distribution (min, p05, p25, median, p75, p95, max) of the pooled fitted `int − add` and `add − blend` RMS conditional on the injected RMS (0, 0.15, 0.25, 0.4, 0.8, 1.5 and the additive levels), by season and for the 2022-fold-only RMS, plus P(fitted ≤ 0.157) and P(fitted ≤ 0.25) per level with Wilson intervals, including how often true 0.4, 0.8 and 1.5 produce a fitted adjustment as small as 0.157. Sampling statements under the synthetic model, not posteriors.
2. **Procedure contrast F versus E on matched datasets.** Paired differences of fitted RMS, realized gain, decision-interval width, support rates, conditional-oracle coverage and bias, plus the unconditional rolling-procedure table.
3. **Gate decomposition, reported separately for `H_int` and `H_add`.**
   1. Individual pass rates of the four frozen support conditions (positive lower bound, Holm pass, placebo superiority, stability), with stability split into seasonal and early-week (weeks ≤ 4) parts and into team score, margin and total.
   2. Cumulative pass rates in the declared diagnostic order: lower bound → Holm → placebo → seasonal stability → early-week stability.
   3. Sole-failing-gate rates.
   4. The joint failure distribution over gate patterns.
   5. The registered statistical support `S_int` or `S_add` exactly as frozen (the four conditions only; not redefined to include practical relevance or `U`).
   6. The point estimate `g ≥ δ`.
   7. `L > δ`.
   8. `R < δ`.
   9. Unresolved practical magnitude `L ≤ δ ≤ R`.
   10. Useful improvement over the blend (`U`, a separate requirement).
   11. The final disposition.

   The nominal Holm family-wise rejection rate (the probability that at least one true null is rejected) is reported separately from the probability of passing the complete advancement procedure. All of this is descriptive: no gate is relaxed, removed or reordered for selection.
4. **Mechanism diagnostics (outcome-free structure).** Share of injected signal variance and of fitted adjustment variance in weeks ≤ 4 and by week bucket; input-state mix by week (data-informed, thin, prior-only).
5. Additive and interaction results are always separate tables; additive 1.2 is labeled a sensitivity scenario.
6. Interval-width distributions by scenario, oracle Monte Carlo SE, resource use, thread verification, seeds and the declaration hash.

### 3.8 Acceptance criteria and stop rules

**Acceptance (numeric, none relaxable):** every receipt passes; ledger count 12 before and after; reproducibility check 1 matches the completed study within 1e-12 with identical labels; reproducibility check 2 is byte-identical; E's 2022 fold equals F bitwise on every dataset; training column means |·| ≤ 1e-12 and no zero-variance column in every fold fit; calibration `E|ε| = 9.303 ± 0.005` recorded; the declared set completes within 16 CPU-hours and 3 GiB per worker; `verify-currency` shows no completed stage stale; the supplement touches no pinned or completed-stage dependency.

**Stop rules:** any acceptance failure; any real-outcome file or loader touched; a guard or provenance violation; non-determinism; a budget breach or a mandatory set that does not fit; a changed dependency of a completed stage; a ledger count other than 12. On a stop, preserve the evidence and classify it as an implementation defect (fix and rerun the same specification) or a genuine finding (no rerun or relaxation).

### 3.9 Implementation shape (for a later execution contract after owner review; not authorized now)

New files `scripts/research/e2_supplement.py`, `scripts/research/e2_supplement_worker.py` (importing `e2_synthetic_worker`, `e2_layer`, `e2_placebo` and `e2_decisions` read-only) and `tests/research/test_e2_supplement.py`; worker-large subagents split by file ownership; a fresh worktree.

## 4. Revised look 13 decision memo (Option B working recommendation)

- **Interaction `H_int`.** The fitted RMS sits at the level typical of a zero interaction under the existing training and shrinkage policy: 45% of null datasets fit as small as 0.157, 4.5% at injected 0.4, and none of 2,400 at 0.8 or 1.5. The in-sample interaction block adds almost nothing (`fit_r2` +0.0003 against about +0.0007 expected from noise). That is a statement about the estimator, not proof that the true effect is negligible. The registered decision-interval half-width is small at null (median 0.0041) and widens as the injected effect grows (0.0080, 0.0147 and 0.0273 at 0.4, 0.8 and 1.5), so look 13 can plausibly return "Below" or "Close" for weak effects and an unresolved or above-δ result only for large ones. The supplement quantifies this under the expanding window.
- **Additive `H_add`.** In-sample structure exists and the fitted movement is unusually large (1.21, above all but 0.27% of the modeled additive-0.8 datasets). Whether those movements improve out-of-sample forecasts is unknown, and look 13 is the only registered test of that. The registered half-width at additive 0.8 has median 0.0196, so a decision of "above δ" needs a larger true gain than the withdrawn 0.035 statement implied; the supplement's additive-1.2 scenario shows what is reachable.
- **Value of one registered look.** A single look evaluates both hypotheses independently (separate placebos, a fixed Holm family and separate dispositions). A defensible interaction negative closes that branch with a registered result, while the additive result stands or falls on its own. A failed interaction hypothesis does not make E2 uninformative: the additive layer, `U` and the placebo comparisons remain informative. The cost is one of a finite number of ledger looks and an expected interaction outcome of "Close" or "Below".
- **Options.**
  - **A, proceed as designed:** technically ready, but the pre-run power disclosure would rest on a fixed-fold simulation that look 13 will not use.
  - **B, recommended: revise the prospective execution contract while preserving the frozen hypotheses and safeguards**, using the supplement's expanding-window power disclosure, weak-effect and additive-1.2 expectations and gate decomposition as pre-declared diagnostics. `δ`, `τ_M`, `τ_I`, the joint I1 to I3 hypothesis, `H_add`, the fixed Holm family, placebo mechanics, stability rules, Amendment 16 and the measurement and reliability gates are unchanged, and E2 is not converted to an additive-only experiment.
  - **C, defer and preserve evidence:** reasonable if the supplement shows that the complete procedure essentially cannot pass under plausible effects.
- **Influence on V6 and the Phase F inventory** (no Phase F eligibility, confirmation or adoption is claimed; the parent adoption block and Amendment 16 stay): an interaction negative with additive supported puts an additive matchup layer in the inventory as a research candidate under Phase F's own governance; both negative closes E2 and removes matchup layers from the inventory; interaction supported is research-finalist evidence only; inconclusive defers.

## 5. Remaining execution decisions for the owner

1. Review and approve this supplement design, and write its execution contract.
2. Confirm the 16 CPU-hour ceiling and the projected 7.1 to 7.4 CPU-hours (the benchmark replaces the estimate).
3. Decide whether optional block L is included.
4. Decide whether the look 13 execution contract waits for the supplement's results.
5. Confirm the fitted-RMS comparators for the pre-run declaration (fixed-fold pooled 0.157 and 2022-fold-only 0.165).

## 6. Verification record

- Figures in section 2 were computed from the published `replicates.json` and `oracle.json` by a read-only script; the ratios, shrinkage factor (0.65) and standard error (0.18) in section 1 were recomputed by hand from the stated inputs.
- The contract SHA-256 above was recomputed and matches; `ledger.read_all` returned 12 looks; no stage was published and no run was made.
- This commit touches only `docs/` and `session_logs/`.
