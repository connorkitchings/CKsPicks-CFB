# Probabilistic modeling research (2026-11)

**Status:** Research only. Documentation, one read-only probe script and local lab output. No model, configuration, data lake, schema, web or production change. No 2026 outcome, postseason game, 2020 season or market line was read.
**Created:** 2026-11-29
**Scope:** how to move forecasting toward calibrated win probability, full score distributions and simulation (the style of SP+ and FPI), what the current V5 machinery already provides, and what the data can support. In-game win probability is deferred to the [backlog](../planning/offseason-2027-backlog.md).

Evidence tags follow the [methodology survey](v6-methodology-survey-2026-11.md): `[PC]` primary source, claim confirmed; `[PH]` primary source, hedged or only partly read; `[S]` secondary. External research was gathered by web search on 2026-11-29. Many primary pages were blocked or undecodable, so most external claims below are `[PH]` or `[S]` and are labelled as such.

## 1. How win probability and margin relate

For a forecast margin `mu` (home minus away, points) and an outcome standard deviation `sigma`, a Gaussian margin gives `P(home win) = Phi(mu / sigma)`. A win probability is therefore a re-expression of the margin forecast plus a spread, not a separate model. Three consequences follow:

- **Same ranking, different loss.** A change that improves margin MAE usually improves win probability too, but the converse is weaker: a better `sigma` improves probability scores (log loss, Brier, CRPS) and leaves margin MAE exactly unchanged.
- **The spread matters at both ends.** Too small a `sigma` makes every favourite look too safe, and too large a `sigma` pulls all probabilities toward 0.5.
- **The margin is discrete.** Football margins cluster at 3, 7, 10 and 14, and a game cannot end level. A continuous Gaussian misplaces mass near zero (Section 5, probe P3).

Postgame "deserved win" probability is a different object: it asks how likely a team's in-game performance (efficiency, big plays, field position, turnovers) was to produce a win, independent of the pregame forecast. It is a box-score model and is treated here as diagnostic G1.

## 2. Current V5 probabilistic machinery

All items were verified in the repository and the lab files this session.

- **Rating update.** `src/cks_picks_cfb/ratings/possession_intended_update.py` is a conjugate Gaussian (empirical-Bayes) update with static precision accumulation: `variance = 1/(1/prior_variance + exposure/EXPOSURE_K)` with `EXPOSURE_K = 8.0` and no process-noise drift. (`ratings_lab/kalman.py` belongs to Closed V6, not V5.)
- **Forecast distribution.** Margin and total are separate Gaussian heads. Each gets one empirical outcome variance per target, calibrated rolling-origin on earlier seasons (methodology decision D10). `season_release_predictions` stores `predicted_spread_std_dev` and `predicted_total_std_dev`. The stored margin sigma in the replay is 18.12, 18.04, 17.93 and 17.90 for 2022 to 2025.
- **Internal probabilities.** Strength of schedule, strength of record and wins above average already use internal win probabilities `p_ref,g`; strength of record is a Poisson-binomial over them. They have never been scored or calibrated and are not shown.
- **What is missing.** There is no joint score distribution and no simulation. Every adoption gate is MAE. Gaussian CRPS and 90% coverage are diagnostics. `protocol.yaml` already holds `interval_90_coverage` 0.87 to 0.93, `holdout_finalists {max_per_target: 3, multiplicity: holm}` and `team_clustered_totals` sensitivity.

## 3. External systems

None of the six systems below was confirmed from a full primary methodology page; the table records what was found.

| System | How it produces probabilities | Spread used? | Tag |
|---|---|---|---|
| ESPN FPI | Offense, defense and special-teams ratings in expected points with Bayesian priors (past seasons, returning production, coach, recruiting, transfers); game prediction starts from each team's FPI and adds site, rest and travel; season simulated 10,000 times. The margin-to-probability formula and any sigma are not published. Favoured teams win about 75 to 76% of FBS-vs-FBS games. Postgame "game control" could not be found. | Unclear (inputs listed do not include lines) | `[PH]` for the game and season mechanics, `[S]` for the Bayesian regression |
| SP+ | Opponent-adjusted efficiency ratings. Postgame win expectancy is a box-score model of efficiency, big plays, field position and turnovers, independent of pregame ratings; no formula found. No published margin-to-probability mapping or sigma found. | Unclear | `[S]` |
| FEI | Opponent-adjusted drive efficiency per non-garbage possession, deliberately retrospective. No probability mapping found. | Unclear | `[S]` |
| FiveThirtyEight and nfelo Elo | Standard Elo logistic `1/(1+10^(-diff/400))`; inputs are scores and locations. The Silver Bulletin NFL model states about 21.5 Elo per point of margin and publishes no sigma. K factor, home-field Elo and margin multiplier could not be confirmed. | No (scores and locations only) | `[PC]` for the 21.5 figure, `[S]` otherwise |
| KenPom | Predicted margin from the efficiency gap scaled by tempo, with a normal CDF. Published sigma was not confirmed (a secondary worked example uses 11 for basketball; one analysis found KenPom's own margin error SD about 12.3). The claim that KenPom uses log5 for game probability was not found. | No | `[S]` |
| CollegeFootballData (CFBD) | **Pregame win probability is derived from the point spread** and the historical spread-to-outcome relationship, so it is market-based and L2. In-game win probability is a per-play model using score, time, down, distance, field position, possession and (when reliable) timeouts, with a 2025 model that has regulation, clutch and overtime components; values before 2025 came from retired models and were not backfilled. Postgame win probability uses aggregate efficiency measures, not the in-game path; no formula is given. | **Pregame: yes. Postgame: unclear** | `[PC]` (CFBD methodology page) |

Implications for this project:

- **CFBD pregame win probability and the Pro-Football-Reference model use the spread, so both stay off the ladder** (policy label L2). Only a spread-free system can be a benchmark.
- No source gave a published **college football** sigma. NFL spread-residual sigma is about 13 to 14 `[S]` (Stern 1991; the Pro-Football-Reference page itself was blocked), and one 2021 FBS preprint reports a conditional margin SD of 15.35 against the market spread and an unconditional 21.01 `[PC]`. Neither is comparable to a rating model's own residual (Section 5 measures 16.9 on FBS-vs-FBS games).
- CFBD's own pregame Elo and `home_postgame_win_probability` are in the games table (Section 5, P5).

## 4. Method options

Evidence for each option comes from the research agents' reports unless marked as the project's own inference.

**4.1 Gaussian margin with heteroscedastic sigma (F5-A, F5-B).** `Phi(mu/sigma)` with `sigma` that depends on observable context. A published test of what predicts football error spread was not found `[S]`. The project's own probes (P2) show spread varying with game stage and, mildly, with the size of the predicted gap.

**4.2 Discrete margin and key numbers (F5-D).** One CFB preprint integrates the normal over half-point windows and multiplies by empirical key-number weights (3: 2.7, 5: 0.7), then renormalizes `[PC]`. NFL margins of exactly 3 occur in about 15% of games and exactly 7 in about 9% `[S]`. Ties do not exist in FBS, so the tie mass at zero is split by overtime outcome; this treatment is the project's suggestion, not a cited method. Key numbers matter mostly for cover probabilities at integer lines (an L2 view) and little for win probability except through the mass within a few points of zero.

**4.3 Joint team-score model (owned by F3).** Options are a bivariate normal on (home, away) scores, a Skellam distribution on the margin, a bivariate Poisson with a shared component, and a negative binomial. The bivariate Poisson allows only positive correlation, and Skellam has been reported to overstate draws `[S]`; the soccer evidence does not transfer directly, and no football source for bivariate normal or negative-binomial score models was found. Football scoring comes in units of 3 and 7, so raw count models are suspect (project inference, unverified). Probe P4 gives the project's own evidence on covariance structure.

**4.4 Drive or possession simulation.** Goldner (2012) models drives as an absorbing Markov chain over down, distance and yard line `[PC]`; a preprint extends it with play calling `[S]`. No published drive-level simulation that outputs a full college margin distribution was found. This is the most expensive option and the one that could in principle link to the possession-based V5 ratings.

**4.5 Posterior-predictive propagation of rating variance (F5-E).** By the law of total variance, predictive variance equals game noise plus parameter uncertainty `[S]`. The double-counting risk is the project's inference: a held-out empirical residual variance already contains game noise, rating uncertainty and model error, so adding the rating posterior variance on top counts it twice. The two safe routes are (1) use the held-out residual variance as the total and add nothing, or (2) estimate game noise only from games the ratings did not use, then add per-game rating variance. Methodology decision D10 already uses route (1).

**4.6 Full Bayesian state-space ratings (F1 stretch arm).** Sequential filtering and smoothing of rating state-space models exists and scales linearly in teams and games `[S]`. A Stan play-level CFB model exists `[S]`. No runtime for about 130 teams over 4 to 15 seasons in PyMC, NumPyro or Stan was found; any such figure is unverified, and a benchmark on the real data is required.

**4.7 Scoring rules.** Log loss and the Brier score are strictly proper for win probability; the Brier score decomposes into reliability, resolution and uncertainty (Murphy 1973) `[S]`. CRPS is the proper score for a continuous predictive distribution and has a closed form for a Gaussian `[S]`. The ranked probability score is the cumulative-distribution analogue of Brier over an ordered discrete margin (the identity is general knowledge and was not verified in a source); the sensitivity-to-distance argument for it is disputed in football-forecast evaluation `[PH]`. The assertion that log loss has more power than MAE in paired tests could not be verified in any source, so the project measures it (probe P6). Binned expected calibration error is sensitive to bin count, scheme and norm `[PH]`, which is why this study reports decile reliability tables and logistic recalibration instead of a single ECE. Logistic (Cox) recalibration regresses the outcome on `logit(p)`: a slope below 1 means predictions are too extreme, above 1 too conservative `[S]`. Temperature scaling is a one-parameter Platt scaling `[PC]`. Isotonic regression overfits when data are scarce `[PH]`, so it is not used here.

## 5. Probe results

Command: `CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6 uv run python scripts/research/run_probabilistic_probes.py` (P1 to P4 and P6), then `zsh scripts/ops/with_preview_env.sh uv run python scripts/research/run_probabilistic_probes.py --p5` (P5, read-only Preview lake). `--check` verifies the input hash and reproduces the baseline.
Script: `scripts/research/run_probabilistic_probes.py`, run from the commit that adds it on top of base commit `736ee7d7`. Output: `<lab-root>/output/probabilistic-probes-2026-11-29/` (`probe_report.json`, `p5_report.json`, `overtime_ids.json`).
Inputs:

| File | SHA-256 |
|---|---|
| `output/regular-season-benchmark-2026-11-15/predictions_operational_v5.parquet` | `5651b023a440838b0901863f7629a8ffc913945f9b1768ecb23ce12e82370da2` (matches the audit's prefix `5651b023a440838b`) |
| `output/step3-2026-11-15/predictions_preseason_prior_only.parquet` | `362054dbf711da37aba5b49bd6b3d6fb7b262f2fd1f3cec2124a9a204f35521a` |

Reproduction: the script's first step gives margin MAE 13.345 over 2,998 FBS-vs-FBS games (3,483 games in all). The FBS-vs-FBS flag follows `replay_frozen_p3.py` (feature-frame `FCS == 0`). Comparator is Operational V5; Historical V5 is not used.

**Fitting rule.** The input spans only 2022 to 2025, so recalibration and binned sigma are fit expanding-window (2023 on 2022, 2024 on 2022 to 2023, 2025 on 2022 to 2024) and scored on 2023 to 2025 only. 2022 is never scored. The scored population is 2,264 FBS-vs-FBS decisive games unless stated; ties do not occur.

### P1: win-probability calibration (FBS-vs-FBS, 2023 to 2025, n = 2,264)

Probability is `Phi(mu/sigma)` using the stored rolling-origin sigma.

| Measure | Value |
|---|---|
| Brier | 0.1913 |
| Log loss | 0.5612 (constant base-rate forecast: 0.6779) |
| Logistic recalibration slope / intercept | 1.059 / -0.101 |
| Margin interval coverage at 50 / 80 / 90 / 95% | 53.4 / 83.2 / 92.4 / 95.9% |
| PIT mean and SD (uniform would be 0.5 and 0.289) | 0.483 and 0.275 |

Reliability by decile (mean predicted probability against home win rate): 0.196 vs 0.220, 0.355 vs 0.297, 0.448 vs 0.438, 0.528 vs 0.449, 0.596 vs 0.615, 0.654 vs 0.544, 0.711 vs 0.723, 0.768 vs 0.779, 0.840 vs 0.863, 0.929 vs 0.943 (about 226 games per decile).

Reading: the probabilities are slightly conservative (slope above 1, 92.4% coverage against a nominal 90%, PIT SD below uniform) and a little too favourable to the home side in the middle deciles. All of that is small, and the 90% coverage sits inside the protocol's 0.87 to 0.93 band.

**Post-hoc recalibration, fit on strictly earlier seasons, scored out of sample (n = 2,264):**

| Probability | Log loss | Brier |
|---|---|---|
| Raw `Phi(mu/sigma)` | 0.5612 | 0.19126 |
| Platt (intercept and slope) | 0.5617 | 0.19114 |
| Temperature | 0.5625 | 0.19169 |

Neither recalibration improves log loss, and Platt improves Brier by 0.0001. A post-hoc layer would remove essentially no calibration error from the current probabilities.

**FCS-involved games (2023 to 2025, n = 365 decisive games), reported separately:** log loss 0.2096 is worse than the constant base-rate forecast (0.1627), with slope 1.30 and intercept 1.37. Favourites in these games win about 97% against a predicted 55% to 99%, so the stored sigma, fit on pooled games, is far too wide there. This population needs its own treatment in any probability product.

### P2: heteroscedasticity (FBS-vs-FBS, 2022 to 2025, n = 2,998)

Margin residual SD (actual minus predicted):

| Split | Cells (n) | Residual SD |
|---|---|---|
| Completed-game stage 0 to 4 | 190, 201, 242, 253, 2,112 | 19.10, 19.31, 18.70, 16.52, 16.14 |
| Absolute predicted margin, quartiles low to high | about 750 each | 16.55, 16.56, 16.76, 17.63 |
| Predicted total, quartiles low to high | about 750 each | 16.95, 17.24, 16.75, 16.60 |

Reading: spread is clearly higher in early stages (stages 0 to 2 near 19, stage 4 at 16.1) and rises mildly with the size of the predicted gap. It does not vary with the predicted total. The stored sigma (about 18) is above the FBS-vs-FBS residual SD (16.88) because it is calibrated on all games, and FCS-involved games have SD 18.22 (n = 485).

### P3: margin shape (FBS-vs-FBS, 2022 to 2025, n = 2,998)

| Quantity | Value |
|---|---|
| Share of games with final margin of exactly 1, 2, 3, 4 | 3.4%, 3.2%, 10.9%, 3.6% |
| Exactly 6, 7, 8 | 3.3%, 8.8%, 2.9% |
| Exactly 10, 14 | 4.8%, 4.1% |
| Share with margin of 3 or less | 17.5% |
| Same share implied by the stored Gaussian (continuity-corrected, each game's own `mu` and sigma) | 12.4% |
| Residual skew / excess kurtosis | 0.05 / 0.35 |
| Exact ties | 0 |

Reading: margins of 3 and 7 are far above their neighbours, and there is excess mass near zero (17.5% against 12.4%). The model figure uses the stored sigma, which is wider than the observed FBS-vs-FBS spread, so the true gap is somewhat larger than 5 points. Residual skew is negligible and tails are only mildly heavy.

### P4: joint structure (FBS-vs-FBS, 2022 to 2025, n = 2,998)

| Quantity | Value |
|---|---|
| Corr(margin residual, total residual) | 0.083 |
| Implied Cov(home error, away error) = 1/4 (Var(total error) - Var(margin error)) | -1.54 |
| Implied correlation of home and away errors (equal variances assumed) | -0.011 |
| Corr(abs margin residual, total residual) | 0.081 |
| Corr(margin, total residual) by absolute predicted margin, quartiles low to high | 0.013, 0.038, 0.096, 0.192 |
| Overtime games (n = 134, 4.5%): mean total residual / regulation games | +8.87 / -2.27 |
| Corr(margin, total residual), regulation games only | 0.091 |

Reading: the two teams' score errors are close to uncorrelated, which is the reason the margin and total heads behave almost independently. The coupling that exists is nonlinear: it rises from about 0 for close games to 0.19 in the quartile with the largest predicted margins, and overtime games carry a +8.9-point total residual. A joint score model (F3) should therefore allow regime-dependent covariance rather than a single correlation. Overtime games are identified from plays with `period >= 5` (P5).

### P5: data readiness (read-only Preview lake, completed regular-season games, includes FCS-involved games)

| Season | Games | Plays | Overtime games | `ppa` populated | Timeouts populated | Box score for both teams |
|---|---|---|---|---|---|---|
| 2022 | 854 | 152,761 | 34 | 75.4% | 99.6% | 854 |
| 2023 | 868 | 151,723 | 28 | 75.2% | 99.8% | 868 |
| 2024 | 873 | 154,583 | 35 | 73.9% | 99.8% | 873 |
| 2025 | 888 | 157,920 | 42 | 75.3% | 94.1% | 888 |

Period, clock, down, distance, yards to goal and both scores are 100% populated in every season, and the box-score fields checked (`total_yards`, `turnovers`, `rushing_attempts`, `possession_time`, `first_downs`) are 100% populated. Every game has plays. The play-level fields needed for an in-game model exist for 2022 to 2025; the gaps are `ppa` (about a quarter missing) and 2025 timeouts (about 6% missing).

CFBD `home_postgame_win_probability` benchmark (all completed games in each season, not the 2,998-game subset; free G1 benchmark):

| Season | Coverage | Correlation with final margin | Log loss | Brier | Accuracy | n scored |
|---|---|---|---|---|---|---|
| 2022 | 100.0% | 0.798 | 0.291 | 0.0882 | 87.5% | 854 |
| 2023 | 100.0% | 0.793 | 0.281 | 0.0891 | 87.4% | 868 |
| 2024 | 99.8% | 0.798 | 0.288 | 0.0895 | 87.0% | 871 |
| 2025 | 100.0% | 0.825 | 0.239 | 0.0739 | 90.3% | 888 |

2025 differs from the earlier three seasons. The cause was not investigated (CFBD describes a 2025 model update, `[PC]`, but the link to this change is a hypothesis). Whether this postgame figure uses the spread is unclear from CFBD's documentation, so it is a diagnostic only.

### P6: power

Paired per-game differences, scored seasons 2023 to 2025, FBS-vs-FBS. Block resampling is by season-week (2,000 replicates, seed 20261129). The minimum detectable effect (MDE) is two-sided 5% at 80% power (z = 2.80) and is scaled to n = 2,998 using the block standard error (the game-level figure is also in the report).

**(a) V5 against priors-only (mu changes; relevant to F1 and F2)**, n = 2,264. Differences are priors-only minus V5, so positive favours V5:

| Metric | V5 | Priors-only | Mean diff | Per-game SD | Block 95% interval | MDE at n = 2,998 (block) |
|---|---|---|---|---|---|---|
| Log loss | 0.5612 | 0.6001 | 0.0389 | 0.397 | 0.0199 to 0.0573 | 0.0312 |
| Brier | 0.1913 | 0.2071 | 0.0158 | 0.168 | 0.0076 to 0.0237 | 0.0135 |
| CRPS | 9.470 | 10.071 | 0.601 | 5.49 | 0.306 to 0.903 | 0.493 |
| MAE | 13.260 | 14.027 | 0.766 | 8.92 | 0.300 to 1.234 | 0.798 |

**(b) Constant sigma against stage-and-gap-binned sigma at fixed V5 mu (relevant to F5-B)**, n = 2,264. Bins are early or late stage crossed with terciles of absolute predicted margin, fit on strictly earlier seasons, with a fallback to the pooled variance for cells under 100 games. Differences are constant minus binned, so positive favours binned:

| Metric | Constant | Binned | Mean diff | Per-game SD | Block 95% interval | MDE at n = 2,998 (block) |
|---|---|---|---|---|---|---|
| Log loss | 0.5612 | 0.5616 | -0.00047 | 0.0328 | -0.0019 to 0.0009 | 0.0023 |
| Brier | 0.1913 | 0.1915 | -0.00019 | 0.0115 | -0.0007 to 0.0003 | 0.0008 |
| CRPS | 9.470 | 9.454 | 0.0162 | 0.327 | 0.0022 to 0.0290 | 0.0221 |
| MAE | 13.260 | 13.260 | 0 | 0 | n/a | n/a |

Reading: per-game paired SDs for the probability scores are small when only sigma changes (0.03 log loss) and large when mu changes (0.40). The binned sigma slightly worsens log loss and Brier and slightly improves CRPS, all inside the MDE. Heteroscedasticity exists (P2) but this simple binned form does not convert it into a detectable gain on 2023 to 2025. Block standard errors are 1.0 to 1.3 times the game-level ones, so a game-level interval would be a little too narrow.

**Erratum (2026-11-29).** The projected MDEs above scaled the block standard error by `sqrt(2998/2264)`; the correct projection from n = 2,264 to N = 2,998 is `sqrt(2264/2998)`, so every projected MDE is smaller by a factor of about 0.755. Corrected P6(b) values: log loss 0.0017 (was 0.0023), Brier 0.0006 (was 0.0008), CRPS 0.0167 (was 0.0221). The observed means, intervals and the locked Amendment 18 floors (0.0025 log loss, 0.025 CRPS) are unchanged; the floors sit further above the detectable size than first reported. See [V6 probabilistic readiness](../planning/v6-probabilistic-readiness-2026-11-29.md).

**Population note.** The scored n for these probes is 2,264 because 2022 only trains. Every MDE is quoted at n = 2,998 for comparison with the survey table; the survey's 3,483-game MDEs are for MAE only and are not comparable to probability scores.

## 6. Data inventory and gaps

| Need | Status |
|---|---|
| Pregame margin forecast and stored sigma | Present for 2022 to 2025 regular season (replay file); also in `season_release_predictions` |
| Play state for historical in-game models (period, clock, down, distance, yards to goal, both scores, timeouts) | Present and complete for 2022 to 2025 (P5); 2025 timeouts 94.1% |
| Expected-points added per play (`ppa`) | About 75% populated; a gap for any model that depends on it |
| Team-game box stats for a postgame model | Present for every game in P5 (yards, turnovers, rushing attempts, possession time, first downs); no success rate, explosive plays or field position in the fields checked |
| Overtime flag | Derivable from `period >= 5` (139 games across the four seasons in P5; 134 in the FBS-vs-FBS subset) |
| Free postgame benchmark | CFBD `home_postgame_win_probability`, essentially complete, a diagnostic only |
| Joint score history | Final home and away points available; no joint model fitted |
| Seasons before 2022 | The replay file covers 2022 to 2025 only; earlier seasons need the original rolling-origin run |
| Sigma by FCS involvement | Not modelled; P1 shows FCS-involved probabilities are badly calibrated |
| Market data | Excluded by policy (L2) |

## 7. Compute estimate

These are estimates from array sizes and are **not measured**.

- **Gaussian win probability (F5-A, F5-B, F5-R):** negligible. The probes ran in seconds for about 7,000 rows.
- **Discrete margin by simulation (F5-D):** 10,000 draws for about 3,500 games per season-grid is about 3.5 × 10^7 draws, seconds with numpy; the cost is design and validation, not compute.
- **Posterior-predictive simulation (F5-E):** the same order, given per-team rating variances, which V5 already tracks.
- **Drive or possession Markov simulation:** the state space (down, distance, yard-line bucket, score and time) is large, and each simulated game takes hundreds of transitions. Any figure here would be a guess; a prototype measurement is the first step if F5 or F3 pursues it.
- **Full Bayesian state-space model:** about 130 teams over 4 to 15 seasons, with weekly drift, gives thousands of latent parameters. No runtime was verified; benchmark on the real data before committing. It is an offline stretch arm because it cannot run in the weekly pipeline without a measured budget.

## 8. Recommendation

1. **The current probabilities are usable as they are.** `Phi(mu/sigma)` with the stored sigma has slope 1.06, 90% coverage 92.4% and log loss 0.561 against 0.678 for a constant forecast on FBS-vs-FBS games. Post-hoc Platt and temperature layers give no out-of-sample gain, so F5-R is the lowest priority.
2. **FCS-involved games need their own sigma or an explicit exclusion.** The pooled stored sigma makes their probabilities worse than a constant forecast (log loss 0.210 against 0.163). Treat this as the first probabilistic fix and report FBS-vs-FBS as the headline, as the protocol already does for MAE.
3. **Do not expect large gains from heteroscedastic sigma.** Stage variation is real (SD 19 early against 16 late) but a stage-and-gap-binned sigma is inside its MDE on log loss and Brier. F5-B is worth running only with a sharper form (for example, sigma as a continuous function of games played) and a declared MDE.
4. **F5-D (discrete margin and key numbers) has the clearest measured signal:** margin of 3 or less has 17.5% observed mass against 12.4% under the Gaussian. Its value is mostly for margin-bucket and cover probabilities (L2 views), with a small effect on win probability.
5. **The joint team-score distribution (F3) should allow regime dependence.** Home and away errors are nearly uncorrelated overall, but margin and total errors couple when the predicted gap is large, and overtime adds about +11 points to the total residual relative to regulation.
6. **Postgame win expectancy (G1) is a diagnostic first.** The data are complete, the CFBD postgame probability gives a free benchmark (log loss about 0.24 to 0.29), and any use as a rating input goes through F2's turnover-luck arm under the leakage guard.
7. **A full Bayesian state-space model is an offline stretch arm of F1.** It needs a measured compute budget before it is scoped.
8. **In-game win probability is deferred** (backlog). The play-state data exist for 2022 to 2025.
9. **Power.** Only changes to mu are detectable at the survey's sample sizes (log-loss MDE 0.031 against an observed V5-versus-priors difference of 0.039). Pure-sigma changes have much smaller per-game SDs and their MDEs are about 0.002 on log loss, so they are well powered.

The program changes, the drafted protocol amendment 18 and the owner decisions are in [V6 research program](../planning/v6-research-program.md) and the [protocol](../plans/2026-11-12/02-offseason-research-protocol.md).

## 9. Sources

Tags are as in the header. URLs were returned by the 2026-11-29 research agents; several primary pages were blocked (HTTP 403 or empty) and are marked.

**Win-probability systems**

- CFBD win probability methodology `[PC]`: https://api.collegefootballdata.com/win-probability and https://api.collegefootballdata.com/win-probability.md
- ESPN college FPI `[PH]`: https://www.espn.com/blog/statsinfo/post/_/id/108423/upgrades-sharpen-espns-college-fpi-model and https://africa.espn.com/blog/statsinfo/post/_/id/122612/an-inside-look-at-college-fpi; Wikipedia summary `[S]`: https://en.wikipedia.org/wiki/Football_Power_Index
- Silver Bulletin ELWAY `[PC]`: https://www.natesilver.net/p/how-our-elway-forecasts-work-methodology
- FiveThirtyEight NFL Elo (redirected, not confirmed): https://fivethirtyeight.com/features/introducing-nfl-elo-ratings and https://github.com/fivethirtyeight/data/tree/master/nfl-elo
- SP+ postgame win expectancy, Connelly quoted `[S]`: https://www.saturdaydownsouth.com/lsu-football/unlikeliest-cfb-win-of-the-year-lsu-florida-game-produced-incredible-stat/
- FEI `[S]`: https://withasideofpod.nd.edu/episodes/2-17-on-football-rankings-and-measuring-efficiency-brian-fremeau-fei/
- KenPom (primary blocked) `[S]`: https://www.alphatheory.com/blog/march-madness-2, https://michiganstate.rivals.com/news/dr-green-and-white-men-s-basketball-analysis-kenpom-versus-torvik, https://thebasketballdistribution.blogspot.com/2010/03/point-margin-based-chance-of-win.html, https://kenpom.com/blog/?p=532
- Pro-Football-Reference win probability (blocked): https://www.pro-football-reference.com/about/win_prob.htm
- College football in-game win probability preprint (listed, not read): https://arxiv.org/pdf/2207.13747

**Distributions and simulation**

- CFB spread and margin preprint (conditional SD 15.35, key-number weights) `[PC]`: https://arxiv.org/pdf/2212.08116
- Goldner 2012 Markov chain model of football `[PC]`: https://econpapers.repec.org/RePEc:bpj:jqsprt:v:8:y:2012:i:1:n:9; extension `[S]`: https://arxiv.org/pdf/2103.06939
- NFL margin frequencies `[S]`: https://www.deucescracked.com/blog/nfl-margin-of-victory-data-1999-2025; CFB key numbers `[S]`: https://www.covers.com/ncaaf/how-to-bet-college-football
- Bivariate Poisson and Skellam `[S]`: https://arxiv.org/pdf/2103.07272, https://arxiv.org/pdf/1604.03614, https://typeset.io/pdf/an-application-of-the-generalized-poisson-difference-2g72wekwkw.pdf
- Posterior-predictive variance and double counting `[S]`: https://arxiv.org/pdf/2603.19804, https://www.arxiv.org/pdf/1611.04295, https://arxiv.org/pdf/0802.0754
- State-space ratings `[S]`: https://arxiv.org/html/2308.02414v3 (filtering, no runtimes), https://www.nessis.org/nessis25/Ron-Yurko.pdf (slides not decodable), https://lauerjames.github.io/BLUE
- Wisconsin playoff simulation methodology `[S]`: https://bracketology.engr.wisc.edu/methodology

**Scoring and calibration**

- Calibration and temperature scaling `[PC]`: https://arxiv.org/html/1706.04599
- Calibration error estimators `[PH]`: https://arxiv.org/abs/1909.10155, https://arxiv.org/abs/1904.01685v2, https://arxiv.org/pdf/2012.08668, https://arxiv.org/pdf/2504.18278
- Brier decomposition and proper-score decomposition `[S]`: https://arxiv.org/pdf/1303.6182, https://ar5iv.labs.arxiv.org/html/0806.0813, https://arxiv.org/pdf/2106.14345
- Scoring rules for football `[PH]`: https://arxiv.org/pdf/1908.08980 (Wheatcroft), https://econpapers.repec.org/RePEc:bpj:jqsprt:v:8:y:2012:i:1:n:12 (Constantinou and Fenton), https://ideas.repec.org/a/inm/ordeca/v4y2007i2p49-65.html (Bickel 2007)
- CRPS closed form (PDF not decodable) `[S]`: https://arxiv.org/pdf/1709.04743
- Isotonic against Platt scaling `[PH]`: https://mlanthology.org/icml/2005/niculescumizil2005icml-predicting
- Diebold-Mariano `[S]`: https://www.statsmodels.org/dev/generated/statsmodels.tsa.stattools.diebold_mariano_test.html, https://search.r-project.org/CRAN/refmans/forecast/html/dm.test.html
- Cox calibration `[S]`: https://calzone-docs.readthedocs.io/en/latest/notebooks/cox.html

**Not read directly** (cited through secondary sources): Murphy 1973, Cox 1958, Platt 1999, Gneiting and Raftery 2007, Diebold and Mariano 1995, Stern 1991.

The owner decisions are recorded in program Section 10 (2026-11-29), and amendment 18 is applied in the protocol.
