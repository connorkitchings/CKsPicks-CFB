# V6 Alternative Research Tracks (November 2026)

**Status:** Research design & planning notes (non-authoritative; complements existing plans).  
**Created:** 2026-11-24  
**Scope:** Alternative 3-track V6 modeling strategy for post-2026-12-13 offseason research. No code, model, schema, or production changes are authorized by this document.  
**Related:** [V6 methodology survey](v6-methodology-survey-2026-11.md) · [Offseason research protocol](../plans/2026-11-12/02-offseason-research-protocol.md) · [V5 baseline audit](../plans/2026-11-14/01-v5-baseline-audit-and-analysis-framework.md) · [Ratings laboratory v1](ratings-lab-v1.md)

**Program:** sequenced with the other V6 work in the [V6 research program](../planning/v6-research-program.md) (proposed).

---

## Purpose and Framing

This document outlines a compact, 3-track alternative to piecemeal bridge patches on top of Operational V5:

1. **Track 1 — Unified Prior-Anchored Rating Solver (Spread):** Replace V5's disconnected 4-pass unregularized opponent adjustment + `k=8` conjugate update with a single joint prior-anchored weighted Ridge / MAP solver and tier-conditional preseason priors.
2. **Track 2 — Composite Efficiency Signal (Spread):** Combine scoring efficiency (`ppp`) with deterministic play-level efficiency (`ypp`, success rate / explosiveness) inside or alongside the Track 1 solver, resolving the noise-vs-scoring tradeoff that caused Closed V6 to fail.
3. **Track 3 — Dedicated Pace + Efficiency Totals Model (Total):** Decouple totals upstream from per-possession PPP using clock tempo (plays/game, seconds/play), play style, explosiveness, and weather/venue environment.

All three tracks strictly respect the owner's 2026-11-19 guardrails:
- **Policy:** Strictly L1 (football-only inputs; no market features or market-driven selection).
- **Chronology:** Development seasons 2015–2019 and 2021–2025; 2020 excluded everywhere; postseason excluded from training, calibration, and scoring.
- **Holdout:** 2026 stays sealed as the one-shot confirmation holdout for frozen finalists after the 2026-12-13 final close.
- **Evaluation:** Headline population is regular-season FBS-vs-FBS (FBS-vs-FCS reported separately); two-sided 95% season-week block bootstrap CI (+ game-level sensitivity) with measured `sigma` and CRPS alongside MAE.

---

## Track 1: Unified Prior-Anchored Rating Solver (Spread)

### 1. Problem Diagnosis (Why V5 Struggles Early)

In Operational V5 (`src/cks_picks_cfb/ratings/possession_intended_update.py`), rating estimation is split into two disconnected stages before the Ridge bridge (`src/cks_picks_cfb/forecast/heads.py`):

1. **Unregularized early opponent adjustment (`_four_pass_context`):** Runs 4 fixed-point passes using *only* current-season completed games with no preseason prior anchoring opponent estimates. In Weeks 1–3, sparse/disconnected schedule graphs and FCS blowouts distort opponent adjustments.
2. **Over-aggressive state update (`EXPOSURE_K = 8.0`):** A typical game has ~11–12 eligible possessions. With `k = 8.0` and `prior_variance = 1.0`, a single game immediately receives ~60% weight (`12 / (8 + 12)`), shrinking the preseason prior to ~25% after two games.
3. **Neutral fallback for missing/FCS teams:** Teams without a prior-season predecessor default to `(0.0, 1.0)` (average FBS), driving the +16.2 MAE bias on default-prior away teams observed in Step 4A.
4. **Consequence:** In the November baseline audit, Operational V5 is *worse* than preseason priors alone through Stage 3 on FBS-vs-FBS games (Stage 1: 14.62 vs. 13.23 MAE). Frozen candidate **P3** (12.94 vs. 13.34 FBS-vs-FBS MAE) gained +0.93 early MAE by bolting `FCS`, `E`, `HW`, `WH` dummies onto the Ridge bridge—patching the symptom downstream rather than fixing estimation upstream.

### 2. Mathematical Specification

Standing at forecast cutoff $T$ (admitting only same-season games with `week < target_week`, `kickoff_utc + 6h <= cutoff_utc`, and `game_id != target_game_id`), solve **one joint prior-anchored weighted Ridge / MAP system** over all team offense and defense ratings simultaneously:

$$\min_{\theta_{\text{off}}, \theta_{\text{def}}, \mu, \beta_{\text{hfa}}} \sum_{g \in \mathcal{E}_T} w_g \Big( y_g - \big(\mu + \theta_{\text{off}, i(g)} - \theta_{\text{def}, j(g)} + \beta_{\text{hfa}} h_g\big) \Big)^2 + \sum_{t, r} \lambda_{t,r} \big(\theta_{t,r} - \mu_{0, t, r}\big)^2$$

- **Observation ($y_g$):** Raw team-game efficiency. Track 1 uses **exact Operational V5 `ppp`** so the experiment isolates solver architecture from measurement changes.
- **Observation weight ($w_g$):** $w_g = n_g \cdot \gamma^{\text{age}_g} \cdot w_{\text{fcs}, g}$, where $n_g$ is eligible possessions (exposure), $\gamma \in (0, 1]$ is optional recency decay (default `1.0`), and $w_{\text{fcs}, g} \in (0, 1]$ optionally down-weights FCS games.
- **Venue term ($h_g$):** `+1` for home offense / away defense, `-1` for away offense / home defense (and `0` for neutral site if 2015–2019 neutral flags are included in a sensitivity arm).
- **Tier-conditional preseason prior ($\mu_{0, t, r}^{(s)}$):**
  $$\mu_{0, t, r}^{(s)} = \mu_{\text{tier}(t), r} + \rho^g \big(\theta_{t, r}^{(s-g)} - \mu_{\text{tier}(t), r}\big) + \beta_{\text{ret}} \cdot \text{ret\_std}_{t,s} + \beta_{\text{coach}} \cdot \text{new\_coach}_{t,s}$$
  where $\text{tier}(t) \in \{\text{P4}, \text{G5}, \text{FCS}\}$, $g$ is the calendar-season gap ($g = 2$ across 2019→2021), and $(\mu_{\text{tier}, r}, \rho, \beta_{\text{ret}}, \beta_{\text{coach}})$ are learned strictly on earlier seasons. All non-FBS opponents map to `FCS_COMPOSITE` anchored at $\mu_{\text{FCS}, r}$ instead of neutral `0.0`.
- **Solver & exact posterior uncertainty:** With ~138 FBS teams + 1 `FCS_COMPOSITE`, the parameter vector has ~280 entries. Solving the SPD normal equations $(X^\top W X + \Lambda)\theta = X^\top W y + \Lambda \mu_0$ via dense Cholesky (`scipy.linalg.cho_solve`) runs in < 1 ms per cutoff and directly yields the exact posterior covariance $\Sigma_T = (X^\top W X + \Lambda)^{-1}$. Opponent adjustment happens once, jointly with state estimation, obeying the no-double-counting guardrail.

### 3. Data Requirements (Existing vs. New Needed)

| Data Asset | Purpose in Track 1 | Current Status | Action Required |
|---|---|---|---|
| Historical schedule, outcomes, postseason IDs, V5 feature frame (2015–2019, 2021–2025; 8,520 regular-season games) | Chronology, targets, offsets, baseline reproduction | **Exists locally** (`~/cfb_ratings_lab_v6/source/` & `output/regular-season-benchmark-2026-11-15/`) | None |
| Operational V5 rebuild `observations` & `terminal` (`6a-rebuild-w5-20261007-r2`) | Exact raw `ppp` numerators/denominators with the 1,416 `dip_restore` fixes so Track 1 matches Operational V5 lineage | **In Preview R2** (listed in Nov 14 audit; not mirrored locally) | One-time read-only mirror to `~/cfb_ratings_lab_v6/source/` |
| Season conference & FBS/FCS membership (2015–2019, 2021–2025) | P4 / G5 / FCS tier assignment for `FCS_COMPOSITE` and tier-conditional priors | **Exists locally** (`~/cfb_ratings_lab_v6/source/cfbd-2026-11-15/teams_*.json`) | Pin SHA-256 hashes in run manifest |
| Returning production & head-coach changes (optional, T1-C) | Preseason continuity prior terms (recruiting ablated per survey rec #4) | **Partial:** 2021–2025 returning production local; 2015–2019 not pulled | Optional read-only CFBD pull for 2015–2019 `/player/returning` & `/coaches` |
| Neutral-site flags (2015–2019) | Optional `h_g = 0` sensitivity check across all 10 seasons | **Partial:** 2021–2025 local (`fbs_involved_games`); 2015–2019 in R2 Silver | Optional; not a blocker (Step 4D showed low power) |
| 2026 Holdout Export | One-shot confirmation of frozen finalist only | **Pending 2026-12-13 final close** | Sealed until finalist is frozen |

### 4. Processes & Code to Implement (Isolated to Research)

Zero changes to `src/cks_picks_cfb/season/`, Neon, or `web/`. All components live in `ratings_lab/` and `scripts/research/`:

1. **`src/cks_picks_cfb/ratings_lab/joint_solver.py` (new):**
   - `solve_prior_anchored_ridge(rows, priors, *, lam_off, lam_def, lam_fcs, fcs_weight=1.0, recency_half_life=None, use_neutral_flag=False)`
   - Enforces fail-closed causality (`week < target_week`, `kickoff + 6h <= cutoff`, `game_id != target_game_id`).
   - Emits standard `RatingState` objects (`Rating(mean, variance)` using the diagonal of $\Sigma_T$, plus explanation metadata with effective exposure and prior weight) compatible with `frame_with_candidate_states` and `common_bridge_predictions` in `ratings_lab/evaluation.py`.
2. **`src/cks_picks_cfb/ratings_lab/priors.py` (extend):**
   - Add `TieredPreseasonPrior` alongside `PreseasonPrior`: estimates $(\mu_{\text{P4}}, \mu_{\text{G5}}, \mu_{\text{FCS}}, \rho)$ and optional continuity weights strictly on earlier seasons; anchors `FCS_COMPOSITE` at $\mu_{\text{FCS}}$.
   - Unit tests: future-data deletion test (deleting 2024 Week 8+ leaves all 2024 Week 1–8 states bit-identical) and 2020 exclusion assertion.
3. **`scripts/research/run_track1_solver.py` (new):**
   - Nested earlier-only tuning of 2–3 scalars ($\lambda$, optional $w_{\text{fcs}}$, optional recency half-life) on **selection seasons 2018, 2019, 2021** (Amendment 10: $\ge 3$ earlier training seasons).
   - Single read-out on **2022–2025** (FBS-vs-FBS headline, FBS-vs-FCS secondary; postseason excluded). Never loads 2026.

### 5. Ablation Ladder & Evaluation Gates

| Arm | Changes vs. Operational V5 | Question Answered |
|---|---|---|
| **Baseline** | Operational V5 (13.34 FBS-vs-FBS MAE), Frozen P3 (12.94), Priors-only (14.07) | Exact reproduction check (`max_diff == 0.0`) |
| **T1-A (Pure Solver)** | Keep V5 priors & PPP observations; swap `_four_pass_context` + `k=8` for **Joint Prior-Anchored Ridge** | Does prior-anchored opponent adjustment + tuned $\lambda$ alone fix Stages 0–3? |
| **T1-B (+ Tiered Priors)** | T1-A + learned P4/G5/FCS tier-conditional priors + `FCS_COMPOSITE` | Do upstream tiered priors match or beat P3's downstream bridge dummies? |
| **T1-C (+ Bridge & Continuity)** | T1-B + population-aware bridge intercept (FBS-vs-FCS indicator) + optional returning production / coach-change prior | What is the full Track 1 spread ceiling (MAE, CRPS, bias)? |

**Required reporting (per `conf/research/offseason_2027/protocol.yaml`):**
- Pooled and per-season FBS-vs-FBS (plus separate FBS-vs-FCS): MAE, RMSE, bias, Gaussian CRPS, 90% interval coverage and width.
- Stage-by-stage check: Stages 0–3 must stop losing to preseason priors alone; Stage 4+ must match or beat Operational V5 (12.87 MAE).
- Two-sided 95% season-week block bootstrap CI (+ game-level sensitivity) and **measured `sigma`** vs. both Operational V5 and P3.

---

## Track 2: Composite Efficiency Signal (Spread)

### 1. Problem Diagnosis (The Noise-vs-Scoring Tradeoff)

Two findings in the repository point to the same underlying tension:

- **V5 (`ppp` only) is noisy:** Points per possession conflates sustainable down-to-down dominance with high-variance red-zone finishing, field-goal luck, and turnover bounces. As documented in [adjusted-ypp-predictive-diagnostic.md](../plans/2026-11-19/adjusted-ypp-predictive-diagnostic.md) and [yards-per-play-display.md](../plans/2026-11-19/yards-per-play-display.md), Indiana ranked #5–#12 in opponent-adjusted YPP (and #17 in scoring opportunities per drive) while sitting #39–#47 in V5's PPP offense rating because of red-zone finishing (#84).
- **Closed V6 (play-level only) threw away scoring:** [07-v6-phase5-finishing-drives.md](../archive/plans/2026-09/2026-09-30/07-v6-phase5-finishing-drives.md) dropped actual scoring (`ppp`) entirely in its 4-factor version (`rush_sr`, `rush_expl`, `pass_sr`, `pass_expl`) and trailed V5 by `-0.31` margin MAE (`-0.62` in close games $\le 7$ points) because play-level yards without scoring loses real red-zone and conversion signal.

**Hypothesis:** Combining scoring efficiency (`ppp`) with deterministic play-level efficiency (`ypp` or `success_rate + explosiveness`) inside or alongside Track 1's prior-anchored solver captures both sustainable drive-moving ability and actual scoring conversion—and naturally covers games where `ppp` is quarantined for running-score feed defects.

### 2. Two Competing Architectures (Both Strictly L1)

#### Option 2A — Single-Channel Pre-Solver Composite (`composite_eff`)
Standardize each component using strictly preceding-season terminal cohort moments and form a single blended team-game observation before calling Track 1's joint solver:

$$y_g^{\text{comp}} = (1 - \omega) \cdot z_{\text{ppp}, g} + \omega \cdot z_{\text{play}, g}, \quad \omega \in [0, 1]$$

- Adds **1 scalar hyperparameter ($\omega$)** tuned strictly on selection seasons (2018, 2019, 2021); $\omega = 0$ recovers Track 1 exactly and $\omega = 1$ tests pure play-level efficiency.
- Preserves a **single 1D offense/defense rating per team**, keeping matchup-page explainability clean.
- **Quarantine fallback:** When a game's `ppp` is quarantined for unresolved score attribution, $z_{\text{play}, g}$ remains valid and can enter with reduced weight rather than dropping the game.

#### Option 2B — Two-Channel Rating Ensemble (Separate Solvers → Bridge Weights)
Run Track 1's joint solver independently on:
1. **Scoring channel:** `ppp` (with its own tuned $\lambda_{\text{ppp}}, \rho_{\text{ppp}}$)
2. **Play-efficiency channel:** `ypp` or `sr_expl` (with its own tuned $\lambda_{\text{play}}, \rho_{\text{play}}$)

Pass the resulting 8 unit ratings (`home/away × off/def × scoring/play`) into the Ridge margin bridge (or a 4-term differential bridge). Because play-level efficiency has higher game-to-game and year-to-year stability than `ppp`, separate channels let each use its own optimal regularization and carryover, and let the bridge learn asymmetric offense/defense weights.

#### Play-Level Metric Candidates ($z_{\text{play}}$)
All primary candidates are **100% deterministic** from the same eligible scrimmage play mask (regulation Q1–Q4, `st == 0`, `penalty == 0`, `twopoint == 0`, `garbage == 0`, live plays):
1. **`ypp` (Yards per Play):** Identical to `data/team_stats.py` ([yards-per-play-display.md](../plans/2026-11-19/yards-per-play-display.md)); exposure = eligible scrimmage plays.
2. **`sr_expl` (Success Rate + Explosiveness):** Overall (or rush/pass) success rate + IsoPPP (yards per successful play), reusing `_build_4factor` in `src/cks_picks_cfb/ratings_lab/measurements.py`.
3. **`epa_per_play` (CFBD PPA) — Sensitivity Only:** Per Section 6 of the [methodology survey](v6-methodology-survey-2026-11.md), CFBD's fixed `ppa` model carries mild historical-fitting leakage risk; report it only as a labeled sensitivity reference, never as the primary L1 selection.

### 3. Data Requirements (Existing vs. New Needed)

| Data Asset | Purpose in Track 2 | Current Status | Action Required |
|---|---|---|---|
| Historical Silver `byplay` partitions (2015–2019, 2021–2025; `6a-rebuild-w5-20261007-r2`) | Compute game-level `ypp`, `success_rate`, `explosiveness`, and (sensitivity) `epa_per_play` under exact V5 play filters | **In Preview R2** (already read by `scripts/research/prepare_totals_drive_sample.py` across all 8,520 games) | Mirror or read via pinned `6a-rebuild-w5-20261007-r2` Silver summary hashes |
| Operational V5 `observations` (`ppp`) | Scoring channel for 2A/2B | **Same as Track 1** (in Preview R2) | Reuses Track 1 mirror |
| External API pulls | None | **None needed** | Zero new CFBD or Odds API calls |
| 2026 Holdout Export | One-shot confirmation of frozen finalist | **Pending 2026-12-13** | Include `ypp` / `sr_expl` game observations (or `byplay` pins) in holdout export |

### 4. Processes & Code to Implement (Isolated to Research)

1. **`src/cks_picks_cfb/ratings_lab/measurements.py` (extend):**
   - Register deterministic recipe `v6_ypp_game_v1` emitting team-game-role `ypp`, overall `success_rate`, and `explosiveness` under the exact `_build_4factor` / `data/team_stats.py` eligibility mask and `v5_later_week_6h_v1` availability policy (`kickoff_utc + 6h`, strictly earlier week).
2. **Stage A predictive stability check** (connects to [adjusted-ypp-predictive-diagnostic.md](../plans/2026-11-19/adjusted-ypp-predictive-diagnostic.md)):
   - Measure split-half / week-to-week autocorrelation and rest-of-season PPP predictability of `ppp`, `ypp`, and `sr_expl` on 2015–2019 & 2021–2025 before fitting any spread model.
3. **`scripts/research/run_track2_composite.py` (new):**
   - Starts from the winning Track 1 solver configuration (not V5's `k=8` updater).
   - Tunes $\omega$ (Option 2A) or per-channel $(\lambda, \rho)$ (Option 2B) strictly on **selection seasons 2018, 2019, 2021**, then reports **2022–2025** once (FBS-vs-FBS headline, FBS-vs-FCS secondary). Never loads 2026.

### 5. Ablation Ladder & Evaluation Gates

| Arm | Changes vs. Track 1 Winner | Question Answered |
|---|---|---|
| **T2-Base** | Winning Track 1 solver (`ppp` only) | Anchor comparator (plus Operational V5 & P3) |
| **T2-A1 (`ppp + ypp` composite)** | Single-channel blend $(1-\omega) z_{\text{ppp}} + \omega z_{\text{ypp}}$ inside Track 1 solver | Does adding deterministic YPP reduce scoring noise and beat `ppp` alone? |
| **T2-A2 (`ppp + sr_expl` composite)** | Single-channel blend with Success Rate + Explosiveness | Does SR + Explosiveness beat simpler YPP? |
| **T2-B (Two-Channel Ensemble)** | Independent Track 1 solvers for `ppp` and best play metric → Ridge bridge | Does letting scoring and play-efficiency carry separate $\lambda, \rho$ and bridge weights beat the 1D composite? |
| **T2-Sens (`ppp + epa_per_play`)** | Labeled sensitivity check using CFBD `ppa` | How much gap (if any) exists between deterministic YPP/SR and CFBD's fixed EPA? |

**Success criteria (per `conf/research/offseason_2027/protocol.yaml`):**
- Beats Track 1 winner (and Operational V5 / P3) on 2022–2025 FBS-vs-FBS margin MAE and Gaussian CRPS, with consistent sign in $\ge 3$ of 4 seasons, 90% interval coverage in 87%–93%, and **no close-game ($\le 7$ pt) regression**.
- Report two-sided 95% season-week block bootstrap CI (+ game-level sensitivity) and measured `sigma` vs. Track 1 and Operational V5.

---

## Track 3: Dedicated Pace + Efficiency Totals Model (Total)

### 1. Problem Diagnosis (Why PPP Cannot Predict Totals)

The November baseline audit established that Operational V5 totals cannot be rescued by bridge tweaks alone:

- **Flat predictions:** 13.49 FBS-vs-FBS MAE, predicted SD of **1.57** (vs. 16.90 actual), correlation `+0.164`, beating a constant training-mean total by only **0.07 MAE**.
- **Ruled out:** Step 4C ruled out Ridge shrinkage and sum forms on V5's 4 PPP ratings ($\le 0.02$ MAE gain). Step 3C ruled out *eligible regulation possessions* (`r = +0.065`) because raw possession count correlates `-0.349` with PPP (two weak offenses trading 3-and-outs generate *high* possessions and *low* totals).
- **Three upstream causes:**
  1. **Offense–defense cancellation:** `off_ppp` and `def_ppp` correlate `+0.42` to `+0.51`, reinforcing in margins and canceling in totals.
  2. **Truncated scoring variance:** Garbage-time, non-offense, and OT exclusions strip 14% of points and **20% of total variance** (Step 3B).
  3. **Zero tempo or environment awareness:** [prediction_error_diagnostics_2021_2025.md](../modeling/prediction_error_diagnostics_2021_2025.md) shows large conference total biases (**Big Ten `-6.58`, MAC `-4.82`, Mountain West `-4.23`** vs. AAC `+0.75`, Pac-12 `+0.05`, Big 12 `-0.82`), reflecting clock tempo, run/pass style, and outdoor late-season venues invisible to per-possession PPP.
- **Coverage constraint on existing drive sample:** [offseason_totals_drive_sample.md](../modeling/offseason_totals_drive_sample.md) has only **32.5% complete-game coverage** on `finishing` (975 of 2,998 FBS-vs-FBS games) due to strict score-reconciliation quarantine.

**Hypothesis:** Decouple Totals from Spreads *upstream* by modeling expected game scoring as **expected play volume (clock tempo + style) × expected points-per-play (efficiency + explosiveness)** plus **static venue/seasonal environment**, with verified forecast-vintage weather as a modular overlay.

### 2. Core Mathematical Design (Volume × Efficiency in Play/Clock Space)

Estimate two orthogonal team-level rating families with Track 1's prior-anchored Ridge solver and combine them in a **pooled symmetric team-score model** (`team_pts` for home and away, then summed):

1. **Tempo & Style Ratings (Volume Driver):**
   - **Neutral-script `seconds_per_play`:** Computed strictly on non-garbage, non-two-minute-drill plays (Q1–Q3 or margin $\le 14$, excluding final 2 minutes of Q2/Q4) so trailing hurry-up or leading clock-milking does not distort true pace.
   - **`plays_per_game` (or `plays_per_minute`):** Direct play volume per team.
   - **`pass_rate` (dropbacks / scrimmage plays):** Pass-heavy offenses stop the clock on incompletions and raise scoring variance relative to run-heavy/option teams.
2. **Totals-Specific Efficiency Ratings (Scoring Rate Driver):**
   - **`points_per_play`, `ypp`, and `explosive_rate`** computed with **looser or no garbage-time truncation** (preventing artificial flattening of high-scoring games), plus `non_offense` scoring rate.
3. **Pooled Symmetric Team-Score Head (Additive & Multiplicative):**
   - **Additive:** $\widehat{\text{pts}}_{i \text{ vs } j} = \beta_0 + \beta_{\text{role}} r_i + \beta_{\text{off}} \theta^{\text{eff}}_{\text{off}, i} - \beta_{\text{def}} \theta^{\text{eff}}_{\text{def}, j} + \beta_{\text{pace}} (\tau_i + \tau_j) + \beta_{\text{env}} E_g$
   - **Multiplicative (log-link):** $\log \widehat{\text{pts}}_{i \text{ vs } j} = \text{linear}(\text{pace}, \text{efficiency}, \text{style}, \text{environment})$, with $\widehat{\text{total}} = \widehat{\text{pts}}_{\text{home}} + \widehat{\text{pts}}_{\text{away}}$. The log-link captures tempo × efficiency interaction naturally.

### 3. Data Requirements (Existing vs. New Needed)

Note from [possession_rating_methodology.md](../modeling/possession_rating_methodology.md): **clock fields survive in Silver `plays` and `drives`, but are dropped in `byplay`.**

| Data Asset | Purpose in Track 3 | Current Status | Action Required |
|---|---|---|---|
| Silver `byplay` partitions (2015–2019, 2021–2025; `6a-rebuild-w5-20261007-r2`) | `plays_per_game`, `pass_rate`, `ypp`, `explosive_rate`, looser-garbage efficiency | **In Preview R2** (reused from Track 2) | None beyond Track 2 mirror |
| Silver `drives` & `plays` partitions (2015–2019, 2021–2025; `6a-rebuild-w5-20261007-r2`) | Clock columns (`clock_minutes`, `clock_seconds`, `elapsed`) for neutral-script `seconds_per_play` and time of possession | **In Preview R2** (not mirrored locally) | One-time read-only mirror of Silver `drives` (and `plays` clock columns) for 2015–2025 |
| Static venue & schedule metadata (`game_venues`, CFBD `/venues`) | `dome`, `elevation`, `latitude × calendar_month` (100% point-in-time outdoor seasonal cooling proxy) | **Partial:** 2021–2025 in `game_venues`; CFBD `/venues` is 1 static API call | Join static venue catalog across all 10 seasons (zero lookahead risk) |
| Forecast-vintage weather (wind speed, precip prob) | Modular Tier 2 weather overlay (T3-D) | **In progress** ([model-head-start.md](../plans/2026-11-19/model-head-start.md)): live NWS capture for 2026 w12–14; ECMWF Single Runs 2024–2025; NOAA NDFD archive to investigate for 2022–2025. **Do not use CFBD `/games/weather`** (observed/gridded leakage risk). | Keep strictly modular so Tier 1 (T3-A/B/C) runs across all 10 seasons without blocking on weather history |

### 4. Processes & Code to Implement (Isolated to Research)

1. **`src/cks_picks_cfb/ratings_lab/measurements.py` (extend):**
   - Register `v6_totals_tempo_game_v1` reading Silver `drives` + `byplay` to emit game-level `neutral_sec_per_play`, `plays_per_game`, `pass_rate`, and `unfiltered_ypp` / `explosive_rate` under `v5_later_week_6h_v1` causality and 2020 exclusion.
2. **`scripts/research/run_track3_totals.py` (new):**
   - Runs Track 1's prior-anchored Ridge solver on tempo and totals-efficiency inputs (strictly point-in-time, earlier-only priors).
   - Fits the pooled symmetric team-score head (additive Ridge and L2-penalized log-link GLM) on strictly earlier seasons, selecting hyperparameters on **2018, 2019, 2021** and reporting **2022–2025** once. Never loads 2026.

### 5. Ablation Ladder & Evaluation Gates

| Arm | Changes vs. Operational V5 Totals | Question Answered |
|---|---|---|
| **Baseline** | Operational V5 totals (13.49 FBS-vs-FBS MAE, SD 1.57), training-mean constant (13.56), and Draft S1/S2 on V5 states | Exact reproduction (`max_diff == 0.0`) + closes the V5-state structure question |
| **T3-A (Efficiency + Looser Garbage + Team-Score)** | Track 1/2 ratings (`ypp`, `explosive_rate`, looser-garbage `points_per_play`) in pooled symmetric team-score head (additive & log-link) | How much totals signal is unlocked by removing PPP cancellation and garbage-time truncation? |
| **T3-B (+ True Clock Tempo & Style)** | T3-A + neutral-script `seconds_per_play`, `plays_per_game`, `pass_rate` | Does real clock tempo lift total MAE and predicted-total SD? |
| **T3-C (+ Static Venue & Seasonal Context)** | T3-B + `dome`, `elevation`, `outdoor × month × latitude` | Does static climate/venue context eliminate the Big Ten/MAC/MWC `-4` to `-6.5` total bias? |
| **T3-D (+ Forecast Weather Overlay, 2024–2025 / NDFD)** | T3-C + verified forecast-vintage wind speed & precip probability | What incremental lift does true pregame wind/rain forecast add on outdoor games? |

**Required reporting (incorporating November 19 power & clustering findings):**
- Totals comparisons are well powered (`sigma ≈ 1.5–2.0`, MDE `~0.10` MAE on 2,998 FBS-vs-FBS games).
- Report FBS-vs-FBS (and separate FBS-vs-FCS): Total MAE, RMSE, Gaussian CRPS, **predicted-total SD** (must break out of V5's 1.57), correlation with actual totals, actual-on-predicted calibration slope, and per-conference bias.
- Report two-sided **95% season-week block bootstrap CI**, game-level sensitivity, **and team-clustered sensitivity interval** (home-team design effect is `1.4–1.9` for totals per [v6-methodology-survey-2026-11.md](v6-methodology-survey-2026-11.md)).

---

## Cross-Track Execution Sequence & Protocol Notes

If the owner chooses to pursue this alternative roadmap after the **2026-12-13** final close and 2026 holdout export:

1. **One-time read-only data mirror (before Track 1):** Mirror `observations`, `terminal`, `byplay`, and `drives`/`plays` clock columns from `6a-rebuild-w5-20261007-r2` in Preview R2 to `~/cfb_ratings_lab_v6/source/` with SHA-256 receipts, plus the static CFBD `/venues` table (and optionally 2015–2019 `/player/returning` & `/coaches`).
2. **Execute sequentially:** **Track 1 → Track 2 → Track 3**, each under its own approved `docs/plans/` contract before running.
3. **Statistical power & holdout realism:**
   - Structurally different margin models carry `sigma ≈ 8.3–8.6` against Operational V5 (MDE `~0.50` MAE on 2022–2025; `~1.0+` MAE on a single 750-game season). Track **Gaussian CRPS / RMSE** alongside MAE and evaluate across all rolling-origin seasons with $\ge 3$ training years (`2018–2019, 2021–2025`) during development.
   - Treat the one-shot **2026 holdout** as a **non-regression, calibration, and post-freeze L2 CLV check** (using Weeks 12–15 near-kickoff captures) rather than a 95%-powered proof of a 0.20 margin MAE edge.
   - **L2 post-freeze monitoring:** After freezing a V6 finalist, compare V6 vs. market closing lines by stage and edge bucket to understand where pure L1 football-only modeling is sharp vs. where missing market context (injuries, QB transfers, weather) dominates.
