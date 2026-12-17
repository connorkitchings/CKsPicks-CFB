# Phase C — Power rating construction and validation

- **Status:** In Progress, 2026-12-17. Baseline `524d1778`.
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
