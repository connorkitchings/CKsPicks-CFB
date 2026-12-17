# Phase C — Power rating construction and validation

- **Status:** Implemented 2026-12-17. Look 10 completed. [Neither rating validated](#results-and-decision-december-17-2026). Baseline `524d1778`.
- **Approval:** The owner requested implementation of the end-to-end Phase C plan after reviewing F1. This covers one gated development evaluation (expected ledger look 10), reproduction and disposition. No additional look, Phase D execution, 2026 holdout, publication, remote writes or push.
- **Log:** `session_logs/2026-12-17/02-phase-c-power-ratings.md`. Commit the contract before evaluation and the declaration separately. Merge locally to dev.
- **Parents:** [Completion program](../2026-12-14/v6-research-completion.md), [rating requirements](../../planning/v6-model-specification.md#91-rating-validation-scorecard), [F3](../2026-12-14/f3-possession-team-score.md), [benchmarks](../2026-12-02/simple-benchmarks.md), [protocol](../2026-11-12/02-offseason-research-protocol.md).

## Question and estimators

Does an equally weighted FBS point scale represent future margin and independently useful offensive and defensive contributions? Does possession efficiency add enough to justify its complexity? Expect the correction to help after usable possession evidence accumulates. Both historical candidates and their aggregate forecasting results have been examined already. All decisions are exploratory development findings. Validation here gives no independent holdout or production claim.

- Use only the local pinned regular-season development chain (2015–2019, 2021–2025). Score the same 2,998 FBS games in 2022–2025. Retain the 485 FBS–FCS games for separate reporting. No 2020, 2026, markets, F1 outputs or additional fitted candidates.
- R0 is the prior-anchored scores-only ridge (alpha 10, retention 0.5, shared FCS). Its difference equation supplies the margin-only benchmark. Verify mean-free margins against a direct margin ridge with the same team penalty and half-unit penalty on the doubled venue coefficient. F3-A adds only the frozen possession-efficiency terms. Use prior-season folds and earlier-week evidence available by the first kickoff of each week, with the six-hour score buffer.
- Center offense O and points prevented D separately across contemporaneous FBS teams. Transfer offsets into μ. Check R = O + D, neutral margin = R_home − R_away, and home points = μ + O_home − D_away + h × role, with opposite venue sign for away points. Role is zero at verified neutral sites. No extra pace or venue correction. The per-game score baseline can absorb typical possession volume, so the comparison cannot establish causal pace independence.
- Archive research-only `team_power_rating_v1` rows per arm, season, week and team ID. Include cutoff, reference population, μ, components, uncertainty, completed games, coverage, prior-weight proxy, model/code/input and row provenance. Link game evidence to both snapshots. Mark FCS as a pooled opponent outside the FBS ranking.
- Use 200 paired game-level wild bootstrap draws (seed 20260928), shared perturbations for both scores, refit the ridge with carried preseason states and propagate through centering. Estimate F3 coefficient variation on earlier folds conditional on frozen measurement inputs. Report component SDs as model-based sampling uncertainty, including initial-state limitations. Do not interpret later estimates as observed latent ability. Separately check 90% margin interval coverage using the higher empirical 90th percentile of earlier absolute errors, starting with R0 in 2018/2019/2021 and then each arm's own earlier headline seasons.

## Decision frozen before scoring

Each arm must pass **all** of these tests on the pooled FBS sample.

1. Absolute forecast-minus-actual margin bias ≤ 1 point. Regress actual home margin less the frozen venue contribution on the neutral rating gap. Require slope in [0.85, 1.15] and absolute intercept ≤ 1 point.
2. Paired 95% season-week lower bound for Operational V5 margin MAE minus arm margin MAE > −0.25 point. Positive observed team MAE benefit versus each of zero offense and zero defense, holding the other inputs fixed.
3. Empirical 90% margin interval coverage in [87%, 93%]. Beat the corresponding frozen shuffled control (R0 score shuffle or F3 possession shuffle) with positive paired margin lower bound. A control passing the protocol adoption screen blocks validation.
4. If both pass, prefer R0 unless F3-A gains ≥ 0.15 point of margin MAE over R0 with positive paired lower bound and Holm-adjusted p < 0.05. If only one passes, carry that rating forward. If neither passes, record not validated and remove constructions A/B from the unified Phase D path. An integrity failure stops execution and is documented separately.

Use 2,000 shared season-week resamples, seed 20260928. Holm family covers each arm versus its corresponding control and F3-A versus R0 on margin. Report game-level and team-clustered total sensitivity, SPA/MCS and frozen P3, Elo and V5 comparisons. Before declaration disclose the paired SE and MDE using the previously examined margin contrast. Do not tune gates to power or evidence.

Report early weeks 0–4, prior-game exposure, absolute neutral gap bands [0,3), [3,7), [7,14), [14,21), [21,∞), individual seasons, calibration, rank churn, prior influence, predictive changes since the prior and previous cutoff, uncertainty reliability and representative team trajectories. These diagnostics cannot change eligibility.

## Execution, validation and stop rules

1. Test chronology and future perturbations, signs, pooled FCS, neutral sites, cold starts, centering, reconstruction to 1e-9, uncertainty, duplicates, calibration and every decision branch. Verify pinned hashes, parity, coverage, development years and matched comparisons. Run the scoring path with synthetic targets before registration. Prior frozen predictions may be read for parity and power only.
2. Require two byte-identical non-scoring preflights on one clean code commit. Freeze their manifest and verify module and input hashes. Commit the declaration. Register the single look on a clean tree before new real scorecard metrics. Stop on a mismatched ledger, declaration, parent or non-finite result. Reproduction must use the same commit and produce identical immutable outputs without another entry.
3. Archive the scorecard and snapshots, record exposure and disposition, then hand off eligibility and constraints to Phase D. Run focused tests, strict docs build, git diff checks and make check. Mechanical repairs may proceed with a note. Any change to candidates, population, claim, thresholds or scope requires separate approval.

## Results and decision — December 17, 2026

**Not validated.** Neither candidate qualifies as a standalone power rating. Both overstate the home margin on average and fail the calibration intercept requirement. F3-A improves the spread of rating differences, passes the comparison with Operational V5 and retains useful offense and defense information. The shared directional error still disqualifies it. The scorecard cannot isolate a cause for that error.

The evaluation covered 2,998 regular-season FBS matchups in 62 season-week blocks. Error is predicted home margin minus actual home margin. For gains, positive means lower mean absolute error (MAE).

| Frozen check | R0 | F3-A | Pass condition |
|---|---:|---:|---|
| Margin bias | **+1.141** | **+1.288** | Absolute value ≤ 1 |
| Slope | **1.445** | 1.095 | 0.85 to 1.15 |
| Intercept | **−1.509** | **−1.381** | Absolute value ≤ 1 |
| Margin gain vs V5, 95% block interval | **−0.174 [−0.411, 0.055]** | +0.041 [−0.174, 0.250] | Lower bound > −0.25 |
| Offensive contribution to team MAE | +0.757 | +0.893 | Positive |
| Defensive contribution to team MAE | +0.667 | +0.830 | Positive |
| 90% margin interval coverage | 90.96% | 91.66% | 87–93% |
| Margin gain vs matched control | +4.458 [4.065, 4.877] | +0.217 [0.126, 0.307] | Lower bound > 0 |

Bold cells failed. Neither control cleared the adoption screen. F3-A gained **0.216** margin MAE over R0 [0.124, 0.307], Holm p = 0.0015. Each matched placebo comparison also had Holm p = 0.0015. The tie-break never applied because neither arm passed. The cross-model SPA statistic was 4.91 with no exceedances in 2,000 draws. The 90% model confidence set retained only frozen P3 for margin. P3 remains a historical comparator.

### Accuracy and season robustness

| Model | Margin MAE | RMSE | Team MAE | Total MAE | Weeks 0–4 margin MAE | Later margin MAE |
|---|---:|---:|---:|---:|---:|---:|
| R0 | 13.519 | 17.174 | 9.458 | 12.839 | 15.366 | 12.830 |
| F3-A | 13.304 | 16.823 | 9.359 | 12.870 | 15.168 | 12.608 |

Across the matched games, margin MAE was 13.345 for V5, 12.938 for P3 and 13.659 for Elo. In the 815 early games the same references scored 14.546, 13.579 and 15.673. F3-A bias was −0.236 early and +1.857 later. The same split for R0 was −0.376 and +1.707. These descriptive slices identify where the error appeared. They do not authorize an adjustment.

| Season | R0 MAE | F3-A MAE | R0 bias | F3-A bias | R0 slope | F3-A slope |
|---|---:|---:|---:|---:|---:|---:|
| 2022 | 13.610 | 13.541 | +1.860 | +2.095 | 1.391 | 1.012 |
| 2023 | 13.429 | 13.207 | +0.924 | +1.018 | 1.416 | 1.094 |
| 2024 | 13.669 | 13.449 | +0.222 | +0.411 | 1.471 | 1.095 |
| 2025 | 13.374 | 13.027 | +1.567 | +1.642 | 1.494 | 1.175 |

| Absolute neutral gap | R0 games | R0 MAE | R0 bias | F3-A games | F3-A MAE | F3-A bias |
|---|---:|---:|---:|---:|---:|---:|
| Under 3 | 963 | 12.750 | +2.418 | 757 | 12.818 | +2.061 |
| 3 to under 7 | 995 | 13.457 | +1.188 | 853 | 13.570 | +1.794 |
| 7 to under 14 | 807 | 13.846 | +0.451 | 889 | 13.125 | +0.585 |
| 14 to under 21 | 197 | 15.366 | −1.690 | 344 | 13.635 | +0.449 |
| 21 or more | 36 | 18.419 | −3.374 | 155 | 14.504 | +0.625 |

Each rating assigns its own bands. Within-band comparisons involve different games. The F3-A margin gain over V5 had a game-level sensitivity interval of [−0.160, 0.242]. Team-clustered total MAE gain intervals against V5 were [0.354, 0.947] for R0 and [0.273, 0.966] for F3-A. In the separate 485 games with FCS opponents, margin MAEs were 14.614 (R0), 14.625 (F3-A) and 16.003 (V5).

### Updates and uncertainty

| Measure | R0 | F3-A |
|---|---:|---:|
| Margin MAE gain over preseason state | 1.350 [1.130, 1.581] | 1.566 [1.287, 1.859] |
| Gain over previous cutoff | 0.188 [0.125, 0.253] | 0.234 [0.137, 0.335] |
| Median absolute weekly change in R | 0.491 | 0.816 |
| Median / 90th percentile absolute rank movement | 3 / 12 | 3 / 14 |
| Mean conditional SD of O / D / R | 1.52 / 1.44 / 2.17 | 1.53 / 1.45 / 2.18 |
| Mean full width of 90% predictive interval | 59.19 | 58.72 |

Preseason and previous-cutoff comparisons hold the current venue term fixed. At zero completed games for at least one team, both models had margin MAE 17.29. At eight or more games for both teams it was 13.03 for R0 and 12.65 for F3-A. The ridge prior-weight proxy is 10/(10 + completed games), averaging 0.452 at the final 2025 cutoff. It is a shrinkage diagnostic, not an exact influence measure.

A small bootstrap SD did not ensure a more accurate rating. The lowest F3-A matchup SD quartile had margin MAE 14.84 versus 13.38 in the highest. The matchup diagnostic combines team SDs in quadrature and omits covariance. Bootstraps condition on the schedule, measured PPP features and historical R0 predictors for the correction. Resampled movement is not a confidence guarantee for latent ability. The outcome interval check is separate.

### Research examples

These are pregame ratings at the last regular-season cutoff, before the last slate. They are not final standings or published rankings.

| Season | Week | R0 leader (R) | F3-A leader (R) |
|---|---:|---|---|
| 2022 | 15 | Georgia (18.59) | Georgia (27.69) |
| 2023 | 15 | Michigan (20.17) | Michigan (29.04) |
| 2024 | 16 | Notre Dame (17.51) | Ohio State (25.67) |
| 2025 | 16 | Indiana (20.37) | Indiana (29.43) |

At the 2025 cutoff, Indiana's F3-A rating combined +16.45 offense and +12.98 defense. Ohio State combined +10.66 offense and +16.99 defense. The unrounded neutral gap favored Indiana by about 1.77 points. The two teams reached similar overall ratings through different strengths.

### Evidence and reproducibility

- The two preflights at `f0853330cbe0` matched byte for byte. The paired margin proxy SE was 0.04752 and unadjusted MDE was 0.13314. Maximum score reconstruction gap was 1.42e-14 points. The direct margin ridge matched within 4.98e-14.
- Declaration and scoring commit `abb85afddcc8`. One ledger entry, look 10, family `v6_phase_c_ratings`. The report reproduced the immutable stage on the same commit. Local lab path relative to CFB_LAB_LOCAL_ROOT is `output/ratings-lab/v1/runs/phase-c-abb85afddcc8/`.
- `scoring.json` SHA-256 `a5b95564fa7f2b15819bc20b54b7fcb30c4d962332f07d443f6674e5ff821ec9`. All three child hashes matched. The 16,560 rows of `team_power_rating_v1.parquet` link to 5,996 arm-game rows in `games.parquet`. The full scorecard including experience bands, controls, weekly coverage, ranks and all sensitivities is in `metrics.json`.
- Matrix multiplication emitted runtime warnings in existing numerical paths. Component parity and finite-value checks passed. Independent scalar reductions reproduced the decision slopes and intercepts within 1e-10. The paired report rerun used the same numerical environment.

### Phase D handoff

Record the rating disposition as **not validated**. Exclude unified constructions A and B. The [next contract](../2026-12-14/v6-research-completion.md#phase-d-select-and-freeze-expected-scores) can evaluate unrestricted football-only expected scores, including the frozen F3-A forecast, Operational V5 and bounded F4 blends. Include an equal-weight blend and allow fitted weights only from earlier folds. Keep P3 as comparator, F1 ineligible and look 7 closed. Apply team-score selection, season and early safeguards, and matched placebo rules. If no challenger qualifies, freeze V5. This decision neither reopens rating selection nor authorizes Phase D scoring.
