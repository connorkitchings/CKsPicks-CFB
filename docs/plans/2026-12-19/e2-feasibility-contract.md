# E2 feasibility contract (non-scoring), revision 2

- **Status:** Approved 2026-12-19 for non-scoring feasibility implementation and execution. Look 13, Phase F, 2026 access, Production changes and pushes are not authorized.
- **Date:** 2026-12-19
- **Revision:** 2 (supersedes the draft at commit `77c6b20e`).
- **Authorizes:** documentation, and (once this file is committed and validated) the non-scoring work in §2 and §15 only.

## 0. Header, owner decisions and durability

**Owner decisions, 2026-12-19:**

| Decision | State |
|---|---|
| `τ_M = 0.50`, `τ_I = 0.25` | Approved |
| δ = 0.03 and the §6 justification | Approved |
| Joint I1–I3 hypothesis | Retained |
| Frozen Phase D blend as the baseline | Retained |
| 20 deterministic placebo variants | Approved |
| Interaction centering (§4) | Approved |
| Scrambles kept as rushes | Approved |
| Synthetic design (§11) | Approved |
| Compute: 48 CPU-hours, 4 workers, 3 GiB per worker | Approved |
| Outcome-blind boundary (§2) | Retained |
| This contract, as the frozen specification | Approved for non-scoring implementation and execution once committed and validated |
| Look 13, Phase F, 2026 access, Production changes, pushes | Not authorized |

- **Incorporated review:** revision 3, `docs/plans/2026-12-19/e2-matchup-interaction-review.md` at commit `f52a09311cc9da70a154d9555847a3d2b6c979d3`, blob SHA-256 `528546172bc63de89a19e0a47e642072c6de8e14d9be8df57c363c9efcf25c36`, retrievable with `git show`. It is background only: this contract restates the full specification and incorporates nothing by reference.
- **Precedence:** where the review and this contract differ, the contract governs. The differences are listed in §1.
- **Pinning at execution:** the execution session pins this contract's commit and the file's SHA-256. Every receipt records both, and the run refuses to start if the working file's hash differs.
- **Changes:** any scientific change needs a dated amendment, approved by the owner, with its reason and disclosure. No item is provisional.

## 1. Changes from review revision 3

- Interaction terms are centered (§4); the review's "not re-centred" sentence is superseded.
- Scrambles stay as rushes (the review said "passes if identifiable").
- Kneels and spikes are defined by a text rule (§3).
- Measurement formulas, expected-pass initialization, reliability, the prior-only branch and input states are frozen (§3).
- Sparse placebo matching is a deterministic merge algorithm (§8).
- The synthetic design, budget and compute limits are frozen (§11).
- Data access and exports are split into three allowlists (§2).
- Provisional τ and δ are approved.

## 2. Scope, data access and exports

**In scope:**

- point-in-time measurements;
- verification of the earlier blend residuals;
- leakage, 2020-exclusion and temporal tests;
- derangement feasibility and matching quality;
- real fits for the **2022 fold only** (training seasons 2018, 2019 and 2021);
- the synthetic study.

**Out of scope:** a ledger look, real-outcome fits for 2023–2025, 2026 data, a declaration.

**Permitted vs prohibited:**

- Per-row pregame predictions (the blend, `add`, `int` and placebo predictions on 2022–2025 rows, from 2022-fold coefficients) are permitted. They contain nothing from the target game or after its cutoff.
- **Prohibited:** any statistic computed from a 2022–2025 outcome: errors, residuals, losses, gains, MAE, aggregates of `offense_score`/`defense_score`, and post-cutoff profiles.

**Loader boundary (no mixed-purpose reads):**

- **Schedule loader:** keys, kickoff, teams, site and classification only. It builds `Game` with `home_points = away_points = None` for seasons ≥ 2022 and asserts this.
- **Phase D forecasts:** read only from `forecast_parent.parquet` (schema `forecast_parent_v1`) and earlier-forecast stages, with an explicit column projection. `outcomes.parquet` and `pairs.parquet` are path-refused.
- **Training targets:** a separate loader for allowed scores (2015–2019 and 2021). The season filter is applied before data reaches Python, and the loader asserts that no season ≥ 2022 is returned.
- **Play data:** a situation-projection loader. Inside it, the score at the snap is reduced to a `neutral` flag (|diff| ≤ 14), a clipped diff on neutral plays only, and a garbage-flag consistency check. The kneel, spike and scramble text rules are evaluated first. Then `offense_score`, `defense_score`, `relative_score`, `scoring`, `td_play`, `ppa` and `play_text` are dropped.
- **Combined protections** on the real stages: the path refusal, the metric-key guard and the export-schema allowlist. The metric-key guard is `assert_no_candidate_metric_keys` with the Phase E tokens (`crps`, `log_loss`, `logloss`, `brier`, `coverage`, `width`, `slope`, `gain`, `interval`) plus `mae`, `error`, `residual` and `loss`. Real-stage exports must therefore use names that avoid these tokens (for example `covered_share`, `lambda_coef`, `band_share`, `ci`-free names); a stage that needs such a word fails closed rather than weakening the guard.
- **Join tests:** no real stage holds both a candidate prediction and a 2022+ outcome column; tests assert this.

**Allowlist A (real pregame diagnostics):**

- team-cutoff profiles, each with value, plays, games, state and `inputs_available_at`;
- covered-share tables;
- expected-pass coefficients, convergence, and per-season calibration-in-the-large on plays;
- construction reliability (`k_S`, `r_S`, `λ_S`) and acceptance reliability;
- ambiguous-play shares, kneel/spike shares and the scramble-text share;
- derangement diagnostics;
- 2022-fold standardization parameters, training column means, `σ̂²`, `β`, `γ` and the training-row fit statistics (allowed because that fold has no headline season);
- per-row pregame predictions;
- RMS and quantiles (1/5/25/50/75/95/99%) of the prediction differences `int − add`, `add − blend`, `int_plc_m − int` and `add_plc_m − add`, pooled and by season;
- the outcome-free correlation between the 2022-fold home-row and away-row `int − add` prediction differences (the `ρ` diagnostic of §6);
- the mean prediction contribution `β·mean(z) + γ·mean(I^c)` on prediction rows (§4).

**Allowlist B (synthetic):**

- per-replicate records and per-scenario rates, gains, intervals, p-values, dispositions, oracle gains, coverage and bias;
- stored only under `e2-feasibility-synthetic-*`, every record carrying `synthetic: true`;
- a receipt asserting that no real outcome file was opened (synthetic outcomes replace every 2018–2025 target);
- the metric-key guard is not applied to this stage; the prefix and provenance checks are.

**Allowlist C (administrative):**

- commit, contract SHA-256 and review pin;
- input hashes, seeds and row counts;
- guard and refusal logs;
- ledger count (= 12);
- environment;
- runtimes, in a separate `runtime.json` as in Phase E.

## 3. Frozen measurement specification

**Eligible plays:**

- V5 filter: regulation, `st = 0`, no penalty, no two-point try, `garbage = 0`, live;
- kicking plays removed (`scrimmage_play_mask`);
- kneels removed: case-insensitive `\bkneel` in `play_text` or `play_type`;
- spikes removed: case-insensitive `\bspike` in `play_text` or `play_type`;
- FBS-vs-FBS games only; overtime excluded.

**Play classes:** pass is `dropback = 1, rush_attempt = 0`; rush is the reverse. Sacks are passes (verify that 100% of "Sack" plays have `dropback = 1`). **Scrambles stay as rushes** (coded "Rush"); their text share is reported as a limitation. Designed quarterback runs are rushes.

**Ambiguous-play cap:** numerator = eligible plays with `rush_attempt + dropback ≠ 1`; denominator = all eligible plays. Cap: ≤ 3.0% in each season 2015–2025 (excluding 2020) and ≤ 2.0% pooled. Ambiguous plays are excluded from every rate and from the expected-pass model.

**Garbage-flag check:** recompute the flag inside the loader from the score at the snap (quarter 3 with |diff| ≥ 35, or quarter 4 with |diff| ≥ 27). It must agree with the stored flag on ≥ 99.9% of plays in each season.

**Success and 20+ definitions:** needed yards = ytg when distance ≤ 0 or distance ≥ ytg > 0, else distance; success when yards ≥ 0.50 × needed (down 1), 0.70 × needed (down 2), 1.00 × needed (down 3 or 4); plays with down outside 1–4 or needed ≤ 0 are dropped (the V5 fail-closed guard). A 20+ play is a play with yards gained ≥ 20.

**Availability policy:** `v5_later_week_6h_v1`: a game contributes to a row's cutoff when its week is earlier than the row's week and its kickoff + 6 h is ≤ the row's kickoff `t`.

### 3.1 Expected-pass model `M_u`

- **Data:** neutral, eligible, unambiguous plays (downs 1–2, |diff| ≤ 14, quarters 1–3) from seasons in [2015, u), excluding 2020. Target: pass.
- **Estimator:** scikit-learn `LogisticRegression(penalty="l2", C=1.0, solver="lbfgs", fit_intercept=True, max_iter=1000, tol=1e-8)`, on features standardized with the training plays' mean and SD.
- **Fixed basis** (hinge `h_c(x) = max(x − c, 0)`):
  - `down2`;
  - distance clipped to [1, 25], plus hinges at 3, 7, 10, 15;
  - yards to goal clipped to [1, 99], plus hinges at 10, 20, 40, 60, 80;
  - score diff clipped to [−14, 14], plus hinges at −7, 0, 7;
  - quarter-2 and quarter-3 indicators;
  - `down2 × distance`.
- No clock. Non-convergence is a stop.
- **Initialization rule:** season u's PROE always uses `M_u` (trained on [2015, u), excluding 2020). 2015 has no `M_2015`, so **2015 PROE is unavailable**; every other input uses 2015.

### 3.2 Inputs at the cutoff

For row (team, season S, week w, kickoff t):

- **Contributing games:** FBS-vs-FBS games of season S, week < w, kickoff + 6 h ≤ t. Each value records `inputs_available_at`, the latest contributing availability, which must be < t.
- **Rates** (pass SR, rush SR, 20+ frequency; offense and defense allowed): the adjusted season-to-date rate `a` from `four_pass_graph` (`src/cks_picks_cfb/ratings_lab/adjusted_game.py`), applied to numerator and denominator rows exactly once, with exposure `n` = plays.
- **`PROE_O`:** `a` = mean(pass − `p̂`) over the team's neutral plays, where `p̂` comes from `M_S`; not opponent-adjusted; `n` = neutral plays.
- **Contrasts:** `C_O = SR_pass,O − SR_rush,O` and `V_D = SR_pass,allowed,D − SR_rush,allowed,D` are differences of the shrunk component profiles `x̂`. `X20_O` and `X20_D` are the shrunk 20+ frequencies.
- **League reference:**
  - `L_{S,w}`: the play-weighted FBS rate over season `S_prev` (the prior season used by the prior; 2019 for S = 2021) plus season S plays before the cutoff. For PROE: the mean residual over season-S neutral plays before the cutoff, or 0 if there are none.
  - `L_u` (a season's end-of-season reference): the play-weighted FBS rate over all of season u; for PROE the mean `M_u`-residual over all season-u neutral plays.

### 3.3 Construction reliability (`r_S`, `m̄_S`)

- `r_S` is the Pearson correlation of odd-game vs even-game half rates (unadjusted, season-demeaned). The pool is FBS team-seasons with ≥ 6 FBS games, over seasons in **[2015, S) for non-PROE inputs and [2016, S) for PROE**, excluding 2020. Each half-rate needs ≥ 40 qualifying plays.
- `m̄_S` is the median per-half exposure.
- **Minimum:** ≥ 200 eligible team-seasons (≥ 6 FBS games, ≥ 40 qualifying plays per half). Below it, the input is unavailable for S, which is a stop. This minimum is never lowered.
- **Pseudo-count:** `k_S = m̄_S (1 − r_S) / r_S`.
- **Prior-only branch:** if `r_S ≤ 0.05`, the input runs the explicit prior-only branch for S: `x̂ = π` and every row is `prior_only`, whatever its games played. No infinity is substituted.

### 3.4 Historical reconstruction, profiles and prior

- **Reconstruction for S:** every season u < S is rebuilt using `M_u` and the four-pass adjustment on season u's games alone. Its final profile is `F_u^{(S)} = (n·a + k_S·L_u) / (n + k_S)`, from all of season u's games with S's `k_S`. This is non-recursive. PROE uses u ≥ 2016.
- **`F_prev` for S** = `F_{S−1}^{(S)}`, built with `M_{S−1}`; for S = 2021, `F_2019^{(2021)}` (built with `M_2019`). So the 2017 source for 2018 uses `M_2017` (trained on 2015–2016).
- **`λ_S`:** the OLS slope of `(F_{u+ℓ} − L_{u+ℓ})` on `(F_u − L_u)` over FBS teams present in both seasons, truncated to [0, 1].
  - Pairs: `u + ℓ < S`, neither season 2020, over [2015, S) for non-PROE inputs and [2016, S) for PROE.
  - `ℓ = 1`, except S = 2021 where `ℓ = 2` (the prior comes from 2019); that case uses the pairs (2015, 2017), (2016, 2018), (2017, 2019); for PROE, (2016, 2018) and (2017, 2019).
  - **Minimum:** ≥ 100 team pairs. Below it, the input is unavailable for S, which is a stop. **The λ = 0 fallback of the draft is removed.**
- **Prior:** `π = L_{S,w} + λ_S (F_prev − L_prev)`, with `L_prev = L_{S_prev}`. A team with no prior season gets `π = L_{S,w}` (`prior_source = league`).
- **Profile:** `x̂ = (n·a + k_S·π) / (n + k_S)`.

### 3.5 Input states

- `data_informed`: ≥ 2 contributing games with qualifying plays and a positive current-season weight (`n > 0`, rates computable).
- `thin`: exactly 1 contributing game with a positive current weight.
- `prior_only`: zero current-season weight (`n = 0`, or a component rate that cannot be computed), or the prior-only branch of §3.3. Then `x̂ = π`.
- `unavailable`: only when `π` cannot be formed.
- **Contrasts** take the weaker of their two components' states, ordered `data_informed > thin > prior_only > unavailable`.
- **Unavailable inputs:** mean imputation in the transformed space. The main-effect column is set to 0, and any interaction containing that input is set to 0 after centering. No missing-value indicators. Counts are recorded.
- **Zero variance:** a training column with SD < 1e-9 on available rows is a stop here (and "unavailable" in look 13). A column is never silently dropped.

### 3.6 Coverage

- An input counts as **covered** only when its state is `data_informed`. Thin and prior-only rows stay in the denominator and are reported separately.
- **Denominators:** the 5,996 headline rows pooled, and per band, where the band is the unit's own count of prior FBS-vs-FBS games (0–1, 2–3, 4–5, 6–7, 8+). Training-season coverage is reported separately.
- **Floors:** ≥ 70% pooled, and ≥ 50% in each band from 2–3 up, for each of the five inputs. Band 0–1 is reported with no floor.

### 3.7 Acceptance reliability (separate from §3.3)

Pre-2022 only (2015–2019 and 2021, pooled; PROE on 2016–2019 and 2021).

- **Segments:** two independently built segments per team-season: games 1–4 and games 5 to the end (chronological FBS-vs-FBS games). Each is a **raw segment rate**, with no prior and no shrinkage.
- **Opponent adjustment**, identical in both segments: subtract the play-weighted mean of (opponent's value − league center) over the segment's plays. Opponent values come from a **leave-focal-team-out** `four_pass_graph` over all of the season's FBS-vs-FBS games excluding every game of the focal team, so none of the focal team's later-segment plays can enter the early segment. The league center is the play-weighted rate in that same leave-out set.
- **PROE:** `M_u` residual, unadjusted.
- **Eligibility:** team-seasons with ≥ 8 FBS games and ≥ 40 qualifying plays of each needed class in each segment.
- **Statistic:** the correlation, across eligible team-seasons, of the segment-1 value with the segment-2 value, for each of the five inputs.
- **Interval:** team-season cluster bootstrap, 2,000 resamples, seed `20260928`, percentile 95%.
- **Requirement:** lower bound > 0 with n ≥ 300 eligible team-seasons, not lowered. Otherwise the result is unavailable, which is a stop.

## 4. Arms, centering and ridge

**Notation:** `r` = actual team points − blend expected team points. `z(·)` is an input standardized with the training fold's mean and SD. Offense `O` is the row's team; defense `D` is its true opponent. Profiles are taken at the row's cutoff. All arms use the 2,998 FBS-vs-FBS games of 2022–2025 (5,996 team rows). FBS-vs-FCS rows get no layer; they are reported as `blend` with counts only.

**Main effects `M`:** `PROE_O`, `C_O`, `X20_O`, `V_D`, `X20_D` (definitions in §3.2; `V_D` higher means more pass-vulnerable).

**Arms:**

| Arm | Prediction | Fitted to |
|---|---|---|
| `blend` | Frozen Phase D expected team points | None |
| `add` | `blend + β·z(M)` | `r` on training rows |
| `int` | `blend + β·z(M) + γ·I^c` | `r`, separate fit |
| `int_plc_m`, m = 1..20 | `blend + β·z(M) + γ·I^{c,(m)}` | `r`, independent fit, training interactions deranged by §8 and re-centered |
| `add_plc_m`, m = 1..20 | `blend + β·z(M^(m))` | `r`, independent fit, training inputs deranged by §8 |

In `int_plc_m`, `M` comes from the true opponent and `I^(m)` from donor defenses. In `add_plc_m`, `M^(m)` has offense profiles from donor offenses and defense profiles from donor defenses. Every main effect that appears in an interaction stays in both `add` and `int`.

**Interactions (centered):** `I1 = z(PROE_O)·z(V_D)`, `I2 = z(C_O)·z(V_D)`, `I3 = z(X20_O)·z(X20_D)`, and `I_k^c = z_a·z_b − m_k`, where `m_k` is the mean of `z_a·z_b` over available training rows of the fold.

- Prediction rows apply the frozen training `z` parameters and `m_k`. Units are unchanged (points per unit product of z-scores).
- Placebo fits compute their own `m_k` from their deranged training columns, by the same rule.
- The no-intercept policy is kept.
- **Corrected claim:** every training column has mean exactly 0, so on training rows the layer's mean contribution is exactly 0 and the slopes equal those of a fit with an unpenalized intercept. On prediction rows the mean contribution is `β·mean(z) + γ·mean(I^c)`. That reflects input shift, not bias recalibration, and is reported as a diagnostic.

**Ridge (`τ_M = 0.50`, `τ_I = 0.25`, approved):**

- Objective: `Σ(r − xβ − wγ)² + σ̂²(‖β‖²/0.5² + ‖γ‖²/0.25²)`, unnormalized (the MAP estimate under `β ~ N(0, τ_M²)`, `γ ~ N(0, τ_I²)`). `w` is absent in `add` and `add_plc`.
- `σ̂²` is the sample variance (n − 1) of `r` on the training rows, fixed before the layer is fitted.
- Closed form: `(XᵀX + σ̂² diag(1/τ²))⁻¹ Xᵀr`.
- Units: `β` is points of team score per training-fold SD; `γ` is points per unit product of z-scores.
- Home and away rows enter as separate rows; their dependence is handled by the bootstrap, not the point fit. Placebo fits use identical settings.

**Sign convention:** every comparison reports **gain = reference loss − challenger loss**, where loss is absolute team-score error, as a whole-block, game-weighted mean. Positive favors the challenger.

**Reference comparisons:**

| Comparison | Reference | Challenger | Role |
|---|---|---|---|
| H_int | `add` | `int` | Incremental interaction |
| Interaction placebo | Mean over m of `\|e_int_plc_m\|` | `\|e_int\|` | Pairing control |
| H_add | `blend` | `add` | Additive increment |
| Additive placebo | Mean over m of `\|e_add_plc_m\|` | `\|e_add\|` | Additive control |
| `U` | `blend` | `int` | Useful forecasting improvement |
| Amendment 16 record | V5 | each placebo fit and aggregate | Reported only |

## 5. Temporal schedule and play treatments (restated)

**Measurement construction** (point-in-time, per measurement season S; 2020 excluded throughout):

| Season S | `M_S` trained on | Prior from (`F_prev`) |
|---|---|---|
| 2018 | 2015–2017 | 2017 |
| 2019 | 2015–2018 | 2018 |
| 2021 | 2015–2019 | 2019 |
| 2022 | 2015–2019, 2021 | 2021 |
| 2023 | + 2022 | 2022 |
| 2024 | + 2023 | 2023 |
| 2025 | + 2024 | 2024 |

- Weekly cutoffs use only earlier-week plays available at kickoff + 6 h.
- Opponent adjustment is the four-pass adjuster on that season's games before the cutoff, exactly once. The preflight verifies the adjuster's cutoff behavior.
- Shrinkage pseudo-counts, reliability and prior regressions use the expanding rules of §3 (inputs only, no scores). No later-season information enters an earlier measurement. Performance measures are opponent-adjusted once; PROE is not adjusted by default, and the preflight reports its opponent dependence from inputs only. A defensive "pass rate faced" is excluded as mostly the opponent's choice.

**Residual-model folds** (separate from measurement construction):

| Headline fold | Training residual seasons | Standardization rows | Coefficients |
|---|---|---|---|
| 2022 | 2018, 2019, 2021 | Those training rows | Fixed for the season |
| 2023 | + 2022 | 2018–2022 | Fixed for the season |
| 2024 | + 2023 | 2018–2023 | Fixed for the season |
| 2025 | + 2024 | 2018–2024 | Fixed for the season |

Only the 2022 fold is run under this contract. No season selects or tunes (Amendment 10 satisfied without relaxation). Headline outcomes for 2022–2024 serve as training targets for later folds only inside look 13.

**Play treatments** are those of §3: sacks are passes; scrambles are rushes; designed quarterback runs are rushes; kneels and spikes are excluded by the text rule; ambiguous plays are excluded under the cap; garbage time is excluded via the flag, checked for consistency; penalties, two-point tries, special teams and overtime are excluded. Contrasts and tendencies are used, not levels; duplication with the blend is tested by H_add and the additive placebo, not assumed absent.

## 6. δ justification (approved; δ = 0.03)

1. **What δ is.** A gain of 0.03 points of team-score MAE per team-game: 0.32% of the blend's 9.303. It is a research-relevance threshold for one exploratory decision, set independently of detectability. No minimum detectable effect enters the argument.
2. **Football size (an assumption-dependent illustration, not a bound).** For a correct adjustment `d` added to symmetric errors, gain ≈ `f(0)·E[d²]`.
   - Gaussian errors matched to MAE 9.303: `f(0) = 0.0342`, so RMS `d` ≈ 0.94.
   - Laplace errors: `f(0) = 0.0538`, so RMS `d` ≈ 0.75.
   - Assumptions: small `d`; a correct adjustment (estimation noise needs a larger `d`); a common error shape; a homogeneous `f(0)`. The 0.75–0.94 range moves with these assumptions and is **not a lower bound**.
3. **Margin and total.** Margin adjustment = home − away; total adjustment = home + away. With per-row RMS `σ_d` and home-away correlation `ρ`: RMS margin = `σ_d √(2(1−ρ))`, RMS total = `σ_d √(2(1+ρ))`. Under a common location-scale family, the implied MAE gains are margin ≈ `2(1−ρ)(9.303/13.096)δ` and total ≈ `2(1+ρ)(9.303/12.932)δ`.

   | ρ | RMS margin | RMS total | Margin MAE gain | Total MAE gain |
   |---|---|---|---|---|
   | −0.5 | 1.29–1.62 | 0.75–0.94 | 0.064 | 0.022 |
   | −0.25 | 1.18–1.48 | 0.91–1.15 | 0.053 | 0.032 |
   | 0 | 1.06–1.33 | 1.06–1.33 | 0.043 | 0.043 |
   | 0.25 | 0.91–1.15 | 1.18–1.48 | 0.032 | 0.054 |
   | 0.5 | 0.75–0.94 | 1.29–1.62 | 0.021 | 0.065 |

   - **`ρ` is unknown.** It is not argued from the home and away rows using separate columns. The table spans −0.5 to 0.5. The preflight reports the outcome-free correlation of the 2022-fold home and away `int − add` prediction differences as a diagnostic.
   - Team-score gains do not carry over one-for-one: the interaction can move margin or total more, depending on `ρ`. Margin and total remain stability checks, not the primary metric.
4. **Practical value.**
   - A local Gaussian illustration near an even matchup (margin SD about 16.4): 1 point of margin is about 2.4 percentage points of win probability, so an RMS margin shift of 1.06–1.33 points is about 2.6–3.2 points of win probability. This does not hold away from pick'ems.
   - Relative to recorded gains (all realized; this argument is outcome-blind): δ is 11% of the blend's gain over V5 (0.282), 45% of the blend's gain over its placebo (0.067), 53% of R1's realized gain over R0 (0.0568) and 60% of Increment 4's δ (0.05).
5. **Complexity.** The `int` arm adds three coefficients, the expected-pass model and the five-input measurement pipeline. That maintenance cost needs a gain comparable to the smallest gain previously retained as a research increment, scaled for a second-order effect.
6. **Why 0.03 rather than 0.05.** Interactions are second-order on top of a blend that already absorbs the main signal. 0.05 would demand an RMS correct adjustment of about 1.0–1.2 points per team score, implausible for products of noisy rates. Below about 0.02 (RMS 0.6–0.8) the effect would be within week-to-week noise in the inputs and not worth the complexity.
7. **Exploratory standing.** Exceeding δ confers research-finalist evidence only; never Phase F or production eligibility. Below δ means "practically negligible" for this cycle. `g ≥ δ` (observed) stays distinct from `L > δ` (established).

## 7. Freeze before any real fit

- All of §§3, 4, 5, 8, 9 and the diagnostic lists of §2 are frozen. δ and τ are approved.
- Diagnostics lead to pass or fail only. No iterative feature selection.

## 8. Placebo mechanics and sparse matching

**Base procedure:** a one-to-one derangement of donor **teams** without reuse.

- **Pool:** donor team-week observations (team T, source week). The assigned value is T's profile **at the recipient's cutoff** (T need not play that week).
- **Strata:** (season, week, opponent prior-game band: 0–1, 2–3, 4–5, 6–7, 8+).
- **Exclusions**, enforced by team identity: donor T ≠ the recipient's own team and T ≠ its true opponent.
- **Seeds:** derangement m is seeded by SHA-256(`20260928`, m, season, week, band), with a fixed retry cap for rejection sampling and a deterministic cycle-swap repair.
- Derangements depend only on pregame structure, so the real run and every synthetic dataset share the same 20. Training seasons use the same rule.
- **Kept exactly:** the blend forecasts, every main effect (true opponent), the offense profile for the interaction placebo, rows and folds; tests verify bitwise equality.

**Deterministic merge algorithm:**

1. A stratum with fewer than 4 rows, or with no valid derangement within the retry cap plus cycle-swap repair, merges into the next higher band of the same week (the top band merges into the next lower).
2. Repeat until every stratum is valid or the week is a single stratum.
3. A whole week that is still invalid merges with week w + 1 (the last week merges with w − 1), at most twice. The span is at most 3 consecutive weeks within one season, never across seasons.

**What is preserved:**

- Exact one-to-one donor-team assignment within the final stratum, with availability respected: every donor profile is evaluated at the recipient's cutoff.
- **Marginal preservation, verified rather than assumed:** the preflight checks, per (season, week), whether each team's profile is identical across all kickoffs in that week, and reports the non-identical team-weeks. Exact preservation of the marginal distribution (the multiset of assigned values equals the true-opponent multiset) is claimed **only for single-week strata verified identical**. Deviations are reported with the cross-week metrics.
- Across-week strata preserve team identities but not values: a donor's value is re-evaluated at the recipient's cutoff and may differ by up to two weeks of data.

**Permitted deviations:** week-merged rows ≤ 5% of rows per derangement, separately for training and headline rows. Band mismatches are reported with no cap.

**Diagnostics per m:**

- shares of rows band-merged and week-merged;
- exact-band match share;
- mean |games-played difference| between donor and true opponent;
- donor-true correlation;
- for week-merged rows, mean and maximum |value at the recipient cutoff − value at the donor's own source-week cutoff| in training-SD units;
- per-season Kolmogorov-Smirnov distance between assigned and true profiles for each deranged input;
- the team-weeks whose profile is not identical across kickoffs.

**Failure rule:** a stratum still invalid after the third week, or a breach of the 5% cap, makes derangement m **invalid**. In feasibility that is an acceptance failure and a stop. In look 13, that `*_plc_m` is unavailable under the integrity map. Rows are never dropped, self-assigned or given reused donors to repair a stratum.

**`add_plc`:** the same machinery applied separately: offense profiles deranged among the stratum's offenses (never self) and defense profiles among defenses (never self, never true opponent). 20 independent fits, aggregated as the mean absolute error over m.

**Amendment 16 reporting:** the number of the 20 `int_plc` and 20 `add_plc` fits that individually clear the V5 gates, and the V5 gates applied to the aggregate control (per-row losses averaged over m for team score, margin and total). Governance questions (which control is "the family's negative control", what "clears" means, whether an adoption restriction bars confirmation) belong to Phase F; E2 records and decides none. No placebo variant is selectable.

## 9. Decision rules (restated in full; centering per §4)

**Statistics for every comparison:**

- Two-sided 95% intervals from 2,000 season-week block resamples, seed `20260928`, one shared index matrix.
- p-value: null-centred, one-sided in the claimed direction with the add-one correction, doubled (as in Phase E).
- Game-level and dyadic team-clustered intervals are reported, not decisive.

**Holm** over the fixed family {H_int, H_add}, α = 0.05; both are always in the family.

**Magnitude classes** (gain interval [L, R], mean `g`, δ = 0.03):

| Class | Condition |
|---|---|
| Observed meets δ (descriptive; never establishes) | `g ≥ δ` |
| Improvement above zero established | `L > 0` |
| Above (improvement above δ established) | `L > δ` |
| Below (δ ruled out) | `R < δ` |
| Unresolved | `L ≤ δ ≤ R` |

Above, Below and Unresolved partition every interval.

**Support:**

- `S_int` = (`L > 0` for `int` vs `add`) ∧ Holm pass ∧ (`L > 0` for the interaction placebo) ∧ stability against `add`. Stability: no season worse by more than 0.10, and pooled weeks ≤ 4 not worse, on team score, margin and total.
- `S_add` is the same against `blend`, with the additive placebo and stability against `blend`.
- `U` = (`L > 0` for `int` vs `blend`) ∧ stability against `blend`.

**Unavailable statistics:** if a statistic cannot be computed, its condition is false, its p-value enters Holm as 1, the family stays fixed, and the reason is labelled "unavailable".

**Integrity dependency map** (applied first):

| Failure | Effect |
|---|---|
| Blend rows, 2022–2025 outcomes, earlier blend residuals, measurement inputs, expected-pass models, adjuster, fold verification, leakage test, index matrix, or reproduction | **Invalid evaluation.** No scientific conclusion or disposition; evidence kept |
| `add` | H_add unavailable. H_int unavailable (its reference). `U` and the placebo still computed, but `S_int` is false |
| `int` | H_int, interaction placebo and `U` unavailable. H_add evaluated |
| Any `int_plc_m` | Interaction placebo unavailable, so `S_int` is false |
| Any `add_plc_m` | Additive placebo unavailable, so `S_add` is false |
| V5 files | Amendment 16 record and V5 gates unavailable. Dispositions unaffected; recorded |

**Interaction disposition** (after integrity; exhaustive over `S_int` × class × `U`):

| `S_int` | Class | `U` | Disposition |
|---|---|---|---|
| ✓ | Above | ✓ | Interaction supported above δ and useful over the blend (research-only) |
| ✓ | Above | ✗ | Incremental interaction evidence above δ. **Not** a forecasting improvement over the blend |
| ✓ | Unresolved | ✓ | Supported above zero, magnitude unresolved; improves the blend |
| ✓ | Unresolved | ✗ | Supported above zero, magnitude unresolved; does not improve the blend |
| ✓ | Below | any | Detected but below δ: practically negligible |
| ✗ | Below | any | Close: a practically meaningful interaction is ruled out this cycle |
| ✗ | Above or Unresolved | any | Inconclusive: defer. The failed condition is named (Holm, placebo, stability, unavailable) |

**Additive label** (same grid, against `blend`): supported above δ; supported, unresolved; supported, below δ; ruled out; inconclusive. If the additive label is "supported" and `S_int` is false, the record says **additive-only improvement; no interaction claim**.

`g ≥ δ` is always reported but never establishes that an effect exceeds δ. No row reruns a test, changes a threshold or confers eligibility.

**Also reported:** SPA (benchmark `blend`; models `add`, `int`); MCS at α 0.10 over {V5, `blend`, `add`, `int`}; results by season and for weeks ≤ 4; FBS-vs-FCS counts; exposure and exploratory statements; ledger fields (run ID, commit, protocol hash, family `v6_e2_matchup_interaction`, arm, look count); the power disclosure declared before the run. (These apply to look 13; this contract runs only the synthetic version, §11.)

## 10. External rules pinned by path (commit `77c6b20e`)

| Rule | Path |
|---|---|
| Four-pass adjuster `four_pass_graph` | `src/cks_picks_cfb/ratings_lab/adjusted_game.py` |
| `scrimmage_play_mask` | `src/cks_picks_cfb/data/play_filters.py` |
| Success thresholds 0.5/0.7/1.0, play classes, availability policy `v5_later_week_6h_v1` | `src/cks_picks_cfb/ratings_lab/measurements.py` |
| Play flags, garbage time (Q3 ≥ 35, Q4 ≥ 27) | `src/cks_picks_cfb/features/byplay/enrichment.py` |
| Metric-key guard `assert_no_candidate_metric_keys`, tokens `_FORBIDDEN_KEY_TOKENS` | `src/cks_picks_cfb/ratings_lab/predictive_distributions.py` |
| Injected `Environment`, rehearsal pattern | `scripts/research/phase_e_distributions.py`, `scripts/research/phase_e_rehearsal.py` |
| `Game` contract | `src/cks_picks_cfb/ratings_lab/contracts.py` |
| Phase E `verify-history` receipt | `e27cbda459967c03b0d0be2395d75c5e3181fe9e83b577d2a77fea00295d55b1` |

At execution, the blob hashes of these files at `77c6b20e` are recorded in the receipts, and any difference at the running commit is reported and stops the run unless the file is unrelated to the cited symbols.

## 11. Synthetic sensitivity study

**Structure:** real pregame structure and the real blend forecasts for 2018–2025 rows; synthetic outcomes for every season. Production code paths with an injected `Environment` (the Phase E rehearsal pattern). Every fitted model uses **its own fold transformations**; the oracle standardization below is used only to generate outcomes.

**Signal:** `y = blend + a_add + a_int + ε`.

- `a_add = c_add · u_M·z(M)`, `u_M = (1,1,1,1,1)/√5` over (`PROE_O`, `C_O`, `X20_O`, `V_D`, `X20_D`).
- `a_int = c_int · u_I·I^c`, `u_I = (1,1,1)/√3`.
- `z` and the centering use the oracle standardization over all 2018–2025 rows.
- `c` is set so the RMS over the 5,996 headline rows equals the target: additive {0, 0.8}; interaction {0, 0.4, 0.8, 1.5}.
- The equal positive directions are **one controlled direction**; power may differ for sparse effects or mixed signs. The signal is defined on the *measured* profiles, which is optimistic relative to effects on latent profiles. Both are stated limitations.

**Noise** (total variance `σ²`):

- D1: idiosyncratic only.
- D2: a week shock N(0, 1.0²) for every row of the season-week; a game shock with variance `0.3σ² − 1.0²` shared by both rows (home-away correlation 0.3); idiosyncratic variance `0.7σ²`.
- D3: D2 plus team-season offensive and defensive effects, each N(0, 1.0²), added as `t_off(O) + t_def(D)`; idiosyncratic variance `0.7σ² − 2`.
- Error family: Gaussian or Laplace for the game and idiosyncratic parts; week and team parts are Gaussian.
- **Scale:** one multiplier per (family, dependence) setting, calibrated by Monte Carlo (2×10⁶ draws, seed SHA-256(`20260928`, "calibration", setting)) so that E|ε| = 9.303 ± 0.005. Multipliers are recorded.

**Oracle:** for each replicate, keep its fitted predictions and draw 100 fresh outcome sets (independent seeds, same structure), 599,600 team rows. `θ_rep` = the mean gain over those draws, the replicate's **expected gain**. Coverage = P(`θ_rep` ∈ [L, R]); bias = mean(`ĝ − θ_rep`).

- Each `θ̂_rep` has a Monte Carlo SE from the 100 draws. Report the median SE and the share of replicates where `θ̂_rep` lies within 2 SE of an interval endpoint. Coverage is of the expected gain; the Monte Carlo error is reported separately.

**Scenarios (48):** interaction {0, 0.4, 0.8, 1.5} × additive {0, 0.8} × dependence {D1, D2, D3} × error {Gaussian, Laplace}.

- **Mandatory (30):** all 12 no-interaction scenarios × 1,000 datasets; the 18 Gaussian non-null scenarios × 200. That is 15,600 datasets.
- **Optional (18):** the Laplace non-null scenarios × 200 (3,600 datasets), in this fixed order: interaction 0.8, then 0.4, then 1.5; within that, dependence D3, then D2, then D1; within that, additive 0.8, then 0.
- Full study: 19,200 datasets and 38.4 M bootstrap replicates (`2000 × B` weight matrices times block sums). Derangements and the index matrix are shared across datasets.

**Compute limits:**

- **Threads:** each worker sets `OMP_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `MKL_NUM_THREADS`, `VECLIB_MAXIMUM_THREADS` and `NUMEXPR_NUM_THREADS` to 1 **before importing numpy**, and verifies and records the setting with `threadpoolctl`.
- **Recorded:** aggregate worker CPU (`getrusage` of the children), peak RSS per worker, and the declared selection.
- **Ceiling:** 48 CPU-hours, 4 workers, peak memory ≤ 3 GiB per worker. The budget counts the benchmark, the study, the oracle draws and the reproducibility rerun.
- **Benchmark (synthetic only, before the study):** 10 datasets from a benchmark scenario (null, Gaussian, D3, distinct seeds), run end to end on 4 workers. Record the median and p95 CPU-seconds per dataset (including the oracle) and peak memory per worker.
- **Pre-run declaration:** projection = actual benchmark cost + (declared datasets + 20 reproducibility datasets) × p95 (including the oracle) × 1.25.
  - The mandatory set must fit; otherwise stop and return to the owner.
  - Optional scenarios are added in the fixed order while the projection stays ≤ 48 CPU-hours.
  - The executed set is recorded before any study result exists. The choice is independent of results and of runtimes observed during the study. Mandatory scenarios run first; no result-dependent removal.
- **During the run:** the declared set must complete. Reaching 48 CPU-hours first is a stop. There is no mid-run dropping.
- **Acceptance with omissions:** the study is complete when every declared scenario completes, and all mandatory scenarios are declared. Omitted optional scenarios are listed and Laplace power is reported as unavailable; Laplace size is still covered by the mandatory nulls.

**Reproducibility:** seeds SHA-256(`20260928`, scenario, replicate). The full study runs **once**. Fixed-seed check: replicates 1–5 of four declared scenarios, rerun in a separate process, must match byte for byte (20 datasets): (null, Gaussian, D1); (null, Laplace, D3); (interaction 0.8, Gaussian, D3); (additive 0.8, interaction 0, Gaussian, D2). Results are in a hashed stage.

**Reported per scenario:** P(`L > 0`) for H_int and H_add; P(`g ≥ δ`), P(`L > δ`), P(`R < δ`); P(`S_int`); the top-row rate (`S_int`, Above, `U`); the full disposition distribution; FWER under the joint null P(`S_int` ∨ `S_add`); P(`S_int`) under additive-only; persistence false positives (block-interval validity); placebo pass rates; coverage of the expected gain; bias; `f(0)` approximation accuracy.

**Uncertainty reporting:** Wilson 95% intervals for probabilities. Bias, gains and SEs get a mean with a Monte Carlo SE (SD/√n) and a 95% normal interval.

**Status:** advisory to the look 13 decision, not a gate.

## 12. Acceptance criteria (all numeric)

1. Every receipt passes.
2. Every real preflight (measurements, derangements, 2022-fold fits) runs twice with byte-identical output.
3. Ambiguous plays ≤ 3.0% per season and ≤ 2.0% pooled.
4. Garbage-flag agreement ≥ 99.9% per season.
5. 100% of sacks have `dropback = 1`.
6. Expected-pass convergence in every season.
7. Covered-share floors per §3.6.
8. Acceptance reliability lower bound > 0 with n ≥ 300, for each of the five inputs; construction minimums (≥ 200 team-seasons, ≥ 100 pairs) met for every S and input.
9. No zero-variance column.
10. The 2018, 2019 and 2021 blend forecasts reproduce the Phase E `verify-history` extension to ≤ 1e-9, with out-of-fold provenance.
11. Leakage tests are bitwise-unchanged.
12. Every derangement is valid per §8.
13. Every training column mean has |·| ≤ 1e-12.
14. Synthetic: all declared scenarios complete within the budget, and the fixed-seed check is byte-identical.
15. The ledger has 12 looks.

## 13. Stop conditions

Stop and report; no substitution.

- Any acceptance failure.
- An interaction input that fails coverage, reliability or a construction minimum.
- A leakage, guard or path violation (record the exposure).
- Non-determinism.
- Unverifiable earlier residuals.
- A budget breach, or the mandatory set not fitting the budget.
- A contract file hash mismatch.

## 14. Tests

- Leakage from future plays, scores and games; 2020 exclusion; expected-pass training schedule per season, including 2015 PROE unavailable.
- The `r_S`, `k_S`, `λ_S`, `F_prev` formulas on fixtures, including the 2021 lag 2, the 2017 source with `M_2017`, the minimum counts, and the prior-only branch.
- Input states, contrast weaker-state rule, coverage denominators.
- Acceptance reliability: leave-focal-team-out adjustment (poisoning the focal team's later games leaves segment 1 unchanged).
- The expected-pass basis and estimator settings.
- Ridge closed form, units and penalties; sign convention.
- Training-column means of zero after centering, for real and placebo arms; the frozen transformation applied to prediction rows (perturbing prediction rows leaves parameters unchanged); temporal integrity of `m_k` (poisoning later seasons leaves fold parameters unchanged); mean imputation after centering.
- Derangement constraints by team identity, the merge algorithm, the failure rule, the identical-across-kickoffs check, bitwise preservation of kept inputs.
- Truth table against an independent oracle, including unavailable statistics and Holm with p = 1; the integrity map.
- Schedule-loader null points for seasons ≥ 2022; refusal of `outcomes.parquet` and `pairs.parquet`; the target loader's season filter; score columns dropped after projection; metric-key guard on real stages; the no-co-location join test.
- Synthetic: determinism, signal normalization, scale calibration, the oracle definition, the pre-run declaration rule, thread settings.
- `make check`.

## 15. Deliverables, implementation sequence and boundaries

**Implementation sequence:**

1. Verify the contract pin (commit, SHA-256, review pin) and the ledger count (12).
2. Build loaders and guards (§2) with their tests.
3. Build the expected-pass models, measurements, input states and profiles (§3).
4. Run construction and acceptance reliability, coverage and the ambiguous-play and garbage checks.
5. Verify the earlier blend residuals and run the leakage, 2020 and temporal tests.
6. Build and verify the derangements (§8).
7. Run the 2022-fold real fits and the outcome-free diagnostics (§§2, 4).
8. Run the synthetic benchmark, the pre-run declaration, the study and the reproducibility check (§11).
9. Write receipts `e2-feasibility-*-<commit12>`, a Results section, the session log and a look 13 decision memo (proceed, revise or defer).

**Boundaries:** look 13, an E2 execution contract, Phase F, 2026 data, Production changes and pushes are not authorized. The ledger stays at 12 looks. Look 13 and Phase F remain separately gated.
