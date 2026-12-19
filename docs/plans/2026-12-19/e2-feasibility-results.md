# E2 feasibility results (non-scoring)

- **Status:** Executed 2026-12-19. All 15 acceptance criteria pass; no stop condition was reached. Look 13 recommendation: **revise** before proceeding (see the memo below). Nothing here authorizes look 13, Phase F, 2026 access, Production changes or a push.
- **Contract:** [E2 feasibility contract, revision 2](e2-feasibility-contract.md), pinned at commit `baeba06d33f5daee0a53d79de1e191515698b12f`, file SHA-256 `4ab6b9736063e437052d46e44f1aad4674c99c72fca05b5cbd3aeef0ef1c5c4e`. The contract file is never edited during execution; status and results live only in this document and in the plans index row.
- **Authorized:** the non-scoring work in contract §2 and §15 only. Not authorized: look 13 or any other ledger look, any statistic computed from a 2022–2025 outcome, real fits for 2023–2025, Phase F, 2026 data, Production or Neon changes, pushes, specification changes.

## Implementation clarification (owner-approved 2026-12-19)

**Rule.** The reliability estimate `r_S` (contract §3.3) is handled as follows for each measurement input and each measurement season S:

| `r_S` | Handling |
|---|---|
| `r_S ≤ 0` | **Stop.** The input is unavailable for S. The value is recorded and nothing is substituted. |
| `0 < r_S ≤ 0.05` | `k_S = m̄_S (1 − r_S) / r_S` is finite and positive. `F_u^(S)`, `λ_S` and `π` are computed normally from that `k_S`. Current-season rows take the prior-only branch (`x̂ = π`, state `prior_only`). |
| `r_S > 0.05` | The standard formula and the standard shrinkage `x̂ = (n·a + k_S·π) / (n + k_S)`. |

The code guards against division by zero and against negative `k`.

**Rationale.** Contract §3.3 says the prior-only branch applies when `r_S ≤ 0.05` and also defines `k_S = m̄_S (1 − r_S)/r_S`, which is undefined at `r_S = 0` and negative below it, while §3.4 needs `k_S` to rebuild `F_u^(S)` for earlier seasons even when the current rows run prior-only. The clarification fixes both gaps without a new scientific choice: a non-positive reliability carries no usable signal and stops (consistent with the §3.3 and §13 rule that an input with an unusable construction is a stop), and a small positive reliability keeps a finite pseudo-count so the historical prior is still built by the frozen §3.4 rule.

**Relation to the frozen sections.** It adds no threshold and changes no frozen number in §§3.3–3.5. It only specifies the behavior at and just above zero, which the contract leaves open. The contract file is unchanged.

**Provenance.** This section is committed before the first real measurement run. Every measurement-derived receipt carries a `clarifications` block with this text, its date, and the commit and file SHA-256 of this document as committed with the clarification.

## Implementation notes (not scientific changes)

- **Sack flag (2026-12-19, before any real stage was published).** The first loader flagged any play whose text matched `\bsack`, which also matches fumble recoveries, safeties and penalties. A read-only dry run therefore failed the contract's 100% check on "Sack" plays (agreement 0.91–0.93). The contract's check (§3, §12 item 5) is on plays coded "Sack", so the flag now uses `play_type` only. Plays coded "Sack" had `dropback = 1` in 100% of cases in that dry run. This is an implementation defect in the first loader, fixed under the same specification; no threshold changed.


## Execution record

- **Commits.** Clarification and index row `4837355f`; decision, ridge-layer and placebo modules `10832982`; loaders, selective reader and guard `d257dcaf`; measurement module `c8ef6ec5`; measurements and reliability commands `b37b6d92`; earlier-fold verification `0ff567ea`; synthetic study `c1853c6f`; history, derangement and 2022-fold commands `0e8e97b8`; synthetic structure pin `5287e267`; receipts summary `088e0639`. The documentation commit that adds this section follows them.
- **Real stages** (all at implementation commit `0e8e97b8489c`, all consumed stages current at HEAD under the receipt-currency check; the first measurements and reliability stages published at `b37b6d92` were superseded when `e2_feasibility.py` changed, and nothing consumes them):

| Stage | Identity | Stage SHA-256 |
|---|---|---|
| measurements | `e2-feasibility-measurements-0e8e97b8489c` | `18e02ca3753f502947e20f9b6d111f570a0da542ba8f6c8380b8696c8e06c7f9` |
| reliability | `e2-feasibility-reliability-0e8e97b8489c` | `1bfc941269126950be4c5350560d38ff70300b86e0d467e7d4f5798a53b875d5` |
| derangements | `e2-feasibility-derangements-0e8e97b8489c` | `902e4d90fc6f424310dc6296fe49ede3e6799430a0a66e067eb2498a071e80e8` |
| fold-2022 | `e2-feasibility-fold-2022-0e8e97b8489c` | `35eb4f5c07eaba70f4b86c05f5d4039ef15d99b287863359ebfab33b29d7db30` |
| history | `e2-feasibility-history-0e8e97b8489c` | `969b6587582bbe9d3d3f99b31beb0f5703c10d42e84c0fe27a4e98c74a6dc612` |
| synthetic benchmark | `e2-feasibility-synthetic-benchmark-5287e26795b7` | `95bad8e5c74ad929504292533939740092c583405431ca5c4c64ab1d867e7e7b` |
| synthetic declaration | `e2-feasibility-synthetic-declaration-5287e26795b7` | `ed02d937f157473fe3103b54e52c08601278769a61d1c8e0c0aac557fb6d393e` |
| synthetic study | `e2-feasibility-synthetic-study-5287e26795b7` | `fb7b4897164af817c12b17594e1a54bba494219993ccc5f99b0ec1e94da3c1d2` |
| synthetic reproduction | `e2-feasibility-synthetic-reproduce-5287e26795b7` | `54d889dae8b0e473fa54df386f064ca49a792a5877f9a7742af3110704751940` |
| synthetic summary | `e2-feasibility-synthetic-summary-5287e26795b7` | `afb90fb99d18717708aa406effa1cab854fae21c3347235a21a4184fb1bad2ca` |
| receipts summary | `e2-feasibility-summary-088e063980ee` | `0b800112b31090a55e80ec75bc93073563ab369d0f6f0d52f422087e18d081ac` |

- **Determinism.** The measurements, derangements and 2022-fold commands each rebuilt from scratch in-process and matched byte for byte. The receipts summary was published twice with the same stage SHA-256, and the first reliability stage was also republished identically. The reliability and history stages at `0e8e97b8` have a single recorded build.
- **Exposure statement.** No file named `outcomes.parquet` or `pairs.parquet` was opened by any stage (instrumented access log, recorded in every stage). The training-target loader returned only seasons 2015–2019 and 2021. No statistic was computed from a 2022–2025 outcome, no 2023–2025 fit was made, and 2026 data, Phase F, Production and Neon were not touched. Hash verification of the pinned feature file reads its bytes (which include score columns) to check the SHA-256, but every decode used a column projection or a season filter that excluded them. The only 2022+ score values that existed in process memory were the two play-level score columns inside the situation-projection loader (reduced to a neutral flag, a clipped difference and a garbage check, then dropped) and none reached any export. No guard or refusal event occurred. The ledger still holds 12 looks. Nothing was pushed.

## Acceptance matrix (contract §12)

| # | Criterion | Result | Value |
|---|---|---|---|
| 1 | Every receipt passes | Pass | all ten stages ok, provenance verified, guard clean |
| 2 | Real preflights run twice, byte-identical | Pass | measurements, derangements, 2022-fold rebuilt identically |
| 3 | Ambiguous plays ≤ 3.0% per season, ≤ 2.0% pooled | Pass | max season 0.73% (2025), pooled 0.135% |
| 4 | Garbage-flag agreement ≥ 99.9% per season | Pass | 100% in every season |
| 5 | 100% of sacks have `dropback = 1` | Pass | 34,213 plays coded Sack, 100% |
| 6 | Expected-pass convergence every season | Pass | nine models (2016–2025 excluding 2020), max 334 iterations |
| 7 | Covered-share floors | Pass | pooled 82.2% (floor 70%); every band from 2–3 up at least 99.9% (floor 50%) |
| 8 | Acceptance reliability lower bound > 0 with n ≥ 300; construction minimums | Pass | lowest lower bound 0.043 (`V_D`); n ≥ 648 for every input; minimum 258 team-seasons and 128 pairs |
| 9 | No zero-variance column | Pass | 42 fits, minimum training SD 0.0064 |
| 10 | Earlier blend forecasts reproduce ≤ 1e-9, out-of-fold | Pass | max difference 1.4e-14 over 2,542 rows; 0 rows trained on a later season |
| 11 | Leakage tests bitwise unchanged | Pass | 37 assertions, all true |
| 12 | Every derangement valid per §8 | Pass | 20 `int_plc` and 20 `add_plc`, 0 invalid |
| 13 | Training column means \|·\| ≤ 1e-12 | Pass | max 2.1e-15 across 42 fits |
| 14 | Synthetic complete within budget, reproduction byte-identical | Pass | 48 of 48 scenarios, 19,200 datasets, 0.83 CPU-hours of 48; 40 comparisons identical |
| 15 | Ledger holds 12 looks | Pass | 12 |

## Measurements, reliability and coverage

- The minimum construction reliability `r_S` over all 49 component-season cells is 0.278, so the owner-approved `r_S` clarification (stop at `r_S ≤ 0`, prior-only branch at `0 < r_S ≤ 0.05`) was never triggered. Every cell used the standard branch.
- Smallest construction pools: 258 team-seasons and 128 pairs (2018, `proe_off`, against minimums of 200 and 100).
- Covered share (data_informed) for the 5,996 headline rows: 82.2% pooled for all five inputs. The 0–1 band is 0% by construction (those rows are `thin` or `prior_only`; no floor applies); the 2–3 band is 99.9%–100%; bands 4–5 and above are 100%. The pooled figure is almost entirely a count of games played, not a measurement-quality finding. Training seasons 2018, 2019 and 2021 are 82.3% pooled with the same band pattern.
- Acceptance reliability (leave-focal-team-out, 2,000 cluster resamples, seed `20260928`):

| Input | Correlation | 95% interval | Team-seasons |
|---|---|---|---|
| `PROE_O` | 0.787 | 0.747 to 0.822 | 648 |
| `C_O` | 0.308 | 0.236 to 0.373 | 765 |
| `X20_O` | 0.433 | 0.373 to 0.491 | 776 |
| `V_D` | 0.113 | 0.043 to 0.185 | 776 |
| `X20_D` | 0.415 | 0.354 to 0.473 | 776 |

`V_D` (the pass-versus-rush success-rate contrast allowed by the defense) is the weakest input: its lower bound clears zero but only just.

## Temporal, leakage and history results

- Earlier-residual verification: the 2018, 2019 and 2021 F3-A, V5 and blend forecasts rebuilt from an outcome-isolated pipeline match the stored Phase D history (845, 848 and 849 games). F3-A and V5 columns match exactly; the blend differs by at most 1.4e-14 (floating-point noise from deriving it from margin and total). The Phase E `verify-history` receipt `e27cbda4…` is the receipt the stored history was verified against. The R0 replay over 2,542 games differs by 0.0.
- Leakage receipts (all bitwise unchanged): poisoning every unavailable play, all scores and one later season at target weeks 2018 wk 8, 2019 wk 6, 2021 wk 10, 2022 wk 8 and 2022 wk 1 leaves earlier-cutoff profiles, construction records and expected-pass models unchanged, with a control proving the poison reaches the first later cutoff. Injecting a relabelled 2020 leaves 2021 profiles unchanged. Poisoning all plays from season `u` onward leaves the `M_u` coefficients and predictions unchanged for `u` = 2018, 2019, 2021, 2022. Replacing every row outside the 2018, 2019 and 2021 fold leaves the layer's standardization parameters and `m_k` byte-identical.

## Placebo feasibility and matching diagnostics

- All 40 derangements are valid. The week-merged share is 1.23% of training rows and 1.43% of headline rows (cap 5%), identical across `m` because merging depends only on pregame structure. Band-merged share is 26.3%; the marginal-exact row share is 98.65%. No team-week has a profile that differs across kickoffs. Exact band match for defense donors is 99.0%, for offense donors 81.7% (median over `m`); mean absolute games-played difference is 0.28 for defense donors and 0.46 for offense donors. Median Kolmogorov-Smirnov distance between assigned and true profiles is at most 0.0013 in every season and input. Kept inputs (blend, true-opponent main effects, offense profile of `int_plc`) are bitwise equal in all 40 variants.
- The Amendment 16 record (the number of placebo fits that individually clear the V5 gates, and the aggregate control against V5) was not computed: it needs 2022+ outcomes and belongs to look 13 only.

## Outcome-free 2022-fold diagnostics

- Training rows: 4,398 (1,466, 1,468 and 1,464 for 2018, 2019 and 2021; no missing blend or score). Prediction rows: 5,996 (1,468, 1,500, 1,504 and 1,524). FBS-vs-FCS games, counts only: 120, 118, 121 and 126 for 2022–2025.
- `σ̂²` = 145.24 (training target SD 12.05). Training-row fit statistic `fit_r2`: 0.0129 (`add`), 0.0132 (`int`), 0.0002 to 0.0146 across the 40 placebo fits. Interaction coefficients `γ` = (0.064, 0.129, −0.016).
- Prediction differences (points per team score): `add − blend` RMS 1.21 (by season 1.15 to 1.27); `int − add` RMS 0.157 (0.135 to 0.169 by season; 1%/99% quantiles −0.48/+0.48); `int_plc_m − int` median RMS 0.214 (range 0.158 to 0.322); `add_plc_m − add` median RMS 1.24 (range 1.22 to 1.34).
- Home-row versus away-row correlation `ρ` of `int − add`: −0.009 pooled over 2,998 games (−0.034, −0.036, 0.007, 0.046 by season), inside the −0.5 to 0.5 range the §6 table spans. Mean prediction contribution on prediction rows: `add` −0.0050, `int` −0.0043 (input shift, not bias recalibration).

## Synthetic sensitivity results

Resources: benchmark median 0.116 CPU-seconds per dataset (p95 0.150) including the 100-draw oracle; the declaration projected far below the ceiling and therefore included all 48 scenarios (19,200 datasets, no optional scenario omitted); study 0.79 worker CPU-hours, 0.83 CPU-hours over every phase, wall time 743 s, peak 258 MB per worker, threads verified at 1. The 20 reproducibility datasets (4 scenarios × replicates 1–5) matched byte for byte. In the reproducibility scenario "interaction 0.8, Gaussian, D3" the unspecified additive level was set to 0.

- **Size.** Under the joint null (both effects zero, 1,000 datasets per scenario) the family-wise rate P(`S_int` ∨ `S_add`) is 0.0% to 0.5% in all six settings (Wilson upper bounds at most 1.2%). P(`S_int`) is at most 0.4% in every no-interaction scenario including additive-only. The block-interval false-positive rate of `H_int` (P(`L > 0`) under a true null) is 0.3% to 1.9%, so the intervals are valid and mildly conservative.
- **Power** (Gaussian, 200 datasets per scenario; interaction signal RMS over the 5,996 headline rows):

| Interaction RMS | P(`S_int`) range over D1–D3 and additive 0/0.8 | P(`L > δ`) for `H_int` | Top-row rate (supported above δ and useful) |
|---|---|---|---|
| 0.4 | 3.5% to 12% | 0% | 0% |
| 0.8 | 32% to 38% | 0% | 0% |
| 1.5 | 69% to 80% | 79% to 85% | 47% to 57% |

  Laplace errors (200 datasets): P(`S_int`) 7.5% to 10.5% at RMS 0.4, 44% to 52% at 0.8, 77% to 84% at 1.5; P(`L > δ`) is at most 2% at 0.8 and 92% to 100% at 1.5. Additive-only power for `S_add` (RMS 0.8) is 21% to 22% (Gaussian D1/D2) and 29% to 39% (Laplace).
- **Coverage and bias.** Coverage of each replicate's expected gain for `H_int` is 0.91 to 0.97 across scenarios and mean bias is within ±0.002 points with Monte Carlo intervals that include zero in nearly every cell. The `f(0)` approximation is accurate under Gaussian errors (ratio of means 0.99 to 1.02) and overstates the gain by 6% to 39% under Laplace errors (D2 and D3 about 31% to 39%).
- The scenario tables, per-scenario disposition distributions, oracle statistics and median Monte Carlo SEs are in the synthetic summary stage.

## Implementation clarifications and deviations (none changes the frozen specification)

- **Sack flag** (recorded earlier): the check is on plays coded Sack by `play_type`, not on text.
- **Reliability and construction are computed per component** (seven components); contrasts are differences of shrunk component profiles. PROE uses neutral, unambiguous plays on downs 1–2 in quarters 1–3, the expected-pass model's training domain. The 2020 season is excluded everywhere.
- **Coverage band:** for each input the band is the prior-games count of the team whose profile it uses (offense team for the `_O` inputs, opponent for the `_D` inputs).
- **Placebo reading:** the derangement permutes the stratum's rows, so each (donor team, source week) observation is used once, and the assigned value is the donor's profile at the recipient's cutoff. For `add_plc` the offense role excludes only self, as written in §8. `int_plc` and the defense half of `add_plc` use the same seeded defense derangement. `add_plc` re-standardizes its deranged columns with their own training statistics, which gives exact zero training means; `int_plc` keeps the real fold's `z` parameters and re-centers with its own `m_k`.
- **Synthetic derangements** are derived in-process with the same function and structure as the published derangement stage; the comparison with the published `donor_maps.parquet` was not checked.
- **Receipt currency:** the measurements and reliability stages first published at `b37b6d92` were rebuilt, with the rest of the real chain, at `0e8e97b8` because `e2_feasibility.py` changed afterwards. The synthetic study and the receipts summary are in separate modules so that adding them did not invalidate any published stage; the final `verify-currency` run reports no stale stage.
- **Amendment 16 counts** and the real-stage SPA and MCS comparisons are look 13 items and were not computed.

## Look 13 recommendation: revise before proceeding

The feasibility question is answered: the measurements, placebo machinery, 2022-fold fit and decision rules all run end to end, outcome-blind, and meet every acceptance criterion. The recommendation concerns whether look 13 as specified is worth a ledger look.

1. **The interaction layer's fitted effect is far smaller than δ.** On the 2022-fold fit, `int − add` moves a team-score prediction by an RMS of 0.157 points. By the §6 approximation (gain ≈ `f(0)·E[d²]` with `f(0)` 0.034 to 0.054) even a perfectly correct adjustment of that size would gain about 0.0008 to 0.0013 points of MAE, about 23 to 36 times below δ = 0.03, and estimation noise only lowers it. The δ justification assumed a correct RMS adjustment of 0.75 to 0.94.
2. **The synthetic study says look 13 could not establish an effect above δ at that scale.** At interaction RMS 0.8, `L > δ` was never established under Gaussian errors, and `S_int` held in about a third of datasets; at 0.4 it held in at most 12%. Only an RMS of 1.5 (roughly ten times the fitted size) gave `L > δ` with high probability. The likely look 13 interaction disposition is therefore "Close" or "Detected but below δ", which is a cheap, informative negative result but not evidence for the layer.
3. **The additive layer is the more likely source of signal.** `add − blend` moves predictions by an RMS of 1.21 points per team score, comparable to the simulated additive effect (0.8 RMS, `S_add` power 21% to 39%). `V_D` has the weakest reliability (lower bound 0.043), so the additive layer's defensive pass-vulnerability input is thin.

Recommendation, for the owner's decision: do not move straight to an execution contract. Revise first: (a) decide whether a look whose expected outcome is "Close" justifies spending look 13, or whether the interaction hypothesis should close on the feasibility evidence alone; (b) if look 13 proceeds, state the expected effect scale, the thin `V_D` reliability, and the additive layer's role in the pre-run declaration; (c) consider whether δ = 0.03 and the interaction family remain the right pair given item 1. The evidence also supports deferring if look 13 is better spent elsewhere. Look 13, Phase F, 2026 data, Production changes and pushes remain separately gated.

## Interpretation correction (2026-12-19)

Dated correction to the "Look 13 recommendation" memo above. No historical number in this document is edited; the memo's wording is superseded where it conflicts with this note. Details and reproduced figures are in the [supplement planning review](e2-synthetic-supplement-review.md).

- **Ratio.** The observed fitted `int − add` RMS 0.157 is 4.8 to 6.0 times smaller than the illustrative 0.75 to 0.94 (0.75 / 0.157 = 4.78; 0.94 / 0.157 = 5.99). The "23 to 36" figure is the ratio of squares, that is the ratio of implied MAE gains under gain ≈ `f(0)·E[d²]`; the memo attached it to the RMS in error.
- **Four separate quantities:** the fitted adjustment magnitude (observed: 0.157 interaction, 1.21 additive); the true underlying magnitude (unknown); the expected incremental predictive improvement (a function of the true magnitude and the estimator); the observed predictive improvement (unavailable).
- **A small fitted RMS is not direct evidence of a negligible true interaction.** Ridge with `τ_I = 0.25`, `σ̂²` = 145.24 and 4,398 rows shrinks each `γ` by about 0.65 and each coefficient's standard error is about 0.18, so the fitted `γ` are within noise of zero. The fitted additive RMS 1.21 and `fit_r2` show in-sample structure and forecast movement, which are not out-of-sample improvement.
- **Interval widths.** The memo's "interval half-width about 0.002 / 0.004" came from the oracle's `interval_half_width_se` field (a standard-error scale), not from the registered decision interval, and is withdrawn. The statement that an additive gain of about 0.035 would establish improvement above δ = 0.03 is unsupported and removed. Registered half-widths (pooled median by injected level): `H_int` 0.0041, 0.0080, 0.0147 and 0.0273 at interaction RMS 0, 0.4, 0.8 and 1.5; `H_add` 0.0080 and 0.0196 at additive RMS 0 and 0.8.
- **Fitted-versus-injected statements** are sampling statements about the estimator under the synthetic model: a fitted interaction RMS of at most 0.157 occurred in 45.04% of null datasets, 4.54% at injected 0.4 and 0 of 2,400 at each of 0.8 and 1.5; the observed additive 1.21 is at or above 0.27% of datasets at injected additive 0.8. Additive 1.2 is a sensitivity scenario, not an estimate.
