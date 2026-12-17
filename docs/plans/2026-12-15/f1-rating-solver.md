# V6 F1: a prior-anchored joint rating solver

- **Status:** Scored (2026-12-17): look 9, **no survivor**. See [F1 scoring results](#f1-scoring-results-look-9-2026-12-17). Approvals 1–3 are complete. The owner has not yet decided the disposition (recommended: record no survivor, keep V5, promote nothing).
- **Created:** 2026-12-15 · **Planner:** Sol
- **Approval record:**
  - Owner, 2026-12-15, first review: approved the F1 research direction and the three-arm architecture, and required ten revisions.
  - Owner, 2026-12-15, second review: approved persisting the revised Draft subject to corrections A–G, and recorded decisions 1–5.
  - Owner, 2026-12-16: approved implementation and the non-scoring preflight, subject to three technical clarifications ([Amendment 1](#amendment-1-2026-12-16-implementation-clarifications)), and authorized the read-only mirror described there.
  - Owner, 2026-12-16, preflight review: accepted the implementation (preflight stage `f1-solver-preflight-1296008ac2bc`) as the current research baseline, ratified the P-B reading and approved the direction of the 2015 tier-learning correction. [Amendment 2](#amendment-2-approved-2026-12-16-2015-tier-learning-correction-and-secondary-protections) is a Draft awaiting approval. Look 9 stays undeclared and unscored.
  - Owner, 2026-12-16, Amendment 2: **approved**, adopting Policy B+ for exploratory advancement as an explicit owner judgment, and authorized its implementation and the full non-scoring preflight, twice from a clean commit. Declaration and scoring of look 9 are not authorized.
  - Owner, 2026-12-17: approved approval 3 (§14), including Amendments 1 and 2. Authorized declaration and exactly one scoring look as ledger look 9, accepting the amended preflight (commit `ea39624e8adf`, stage SHA-256 `de18d04b5a18c3e41b9476d319b6557d23c4dbe941063f8dea7db40591652f16`). The owner explicitly accepted the runner's exact inclusive cumulative threshold comparisons (`gain >= limit`); the Amendment 2 simulation allowed a `1e-12` tolerance, so the two can differ only for a gain within `1e-12` of a limit. No code change or further preflight was required.
  - The authorizations still to come are listed in §14.
- **Parents:** [research completion program](../2026-12-14/v6-research-completion.md) Phase B2; [V6 specification](../../planning/v6-model-specification.md); [Track 1 design](../../research/v6-alternative-tracks-2026-11.md#track-1-unified-prior-anchored-rating-solver-spread); [research protocol](../2026-11-12/02-offseason-research-protocol.md) (`conf/research/offseason_2027/protocol.yaml`); [F3 contract](../2026-12-14/f3-possession-team-score.md) (decision template).
- **Logs:** planning in `session_logs/2026-12-15/01-v6-f1-planning.md`; implementation and preflight in `session_logs/2026-12-16/02-v6-f1-implementation.md`; Amendment 2 implementation in `session_logs/2026-12-16/05-v6-f1-amendment2-implementation.md`.
- **Commit policy:** separate planning commit. Each later stage commits on local `dev` under its own approval.

## 1. Question and scope

Hold V5's raw points-per-possession (PPP) measurement fixed. Then ask two questions:

1. Does replacing V5's estimator improve pregame FBS-vs-FBS margins, especially early in the season? V5's estimator is an unanchored four-pass opponent adjustment followed by an exposure update per team-unit, with `EXPOSURE_K = 8`.
2. Do the tiered priors (F1-B) and a population-aware bridge (F1-C) add to that?

The bounds:

- Only inputs from the Operational V5 lineage and from pins of earlier contracts are used.
- No new candidate families, Bayesian state-space models, recruiting, returning-production or coaching inputs, and no further scoring looks.
- 2020, postseason games and 2026 are refused.

F1 owns strength estimation. F3 owns the translation into points, so F1 ratings stay in PPP and Phase C converts them. A negative result closes only this formulation.

## 2. Populations, comparators and the bridge (correction A)

### 2.1 Population

The research population is regular-season games only (protocol: `postseason: excluded` from training, calibration and scoring).

- Postseason keys come from the pinned `output/operational-v5-historical-2026-11-14/postseason_game_ids.json`, the `postseason` pin in `conf/research/offseason_2027/p3_reference.json`.
- Headline population: 2022–2025 FBS-vs-FBS, 2,998 games. FBS-vs-FCS is reported separately.

### 2.2 Comparators and their roles

| Model | Definition | Role |
|---|---|---|
| **Frozen V5** (historical reproduction) | Certified V5 states through `evaluation.common_bridge_predictions` on the full 8,935-game population, which includes postseason | **Reproducibility receipt only.** It must equal `frozen_v5_predictions` within 1e-9. It governs no decision |
| **Operational V5** | The pinned regular-season benchmark `output/regular-season-benchmark-2026-11-15/predictions_operational_v5.parquet` | The protocol comparator. It governs **cumulative eligibility** (§8) and the protocol adoption rules |
| **V5-RS** (regular-season refitted V5 control) | Operational V5 states (`v5-intended-update-corrected-w5-r1/historical-states.parquet`, candidate `v5_game_adjusted_at_cutoff_v1`) through the F1 regular-season bridge (§2.3) | Clean **estimator attribution**: it governs **step A**. Gate: margin and total parity with Operational V5 within 1e-9 (`replay_frozen_p3`'s "baseline" arm covers margin) |
| **Frozen P3** | `replay_frozen_p3.replay` | Reported head to head. Governs nothing |

### 2.3 Regular-season bridge

`common_bridge_predictions` requires the full population, and earlier runners pin its module hash, so it is **not** edited and **not** used for candidates. The F1 bridge reuses the recipe already proven by `replay_frozen_p3`:

- **Frame:** the rebuild feature frame `source/rebuild/6a/6a-rebuild-w5-20261007-r2/forecast/feature_frame.parquet` (pinned in `p3_reference.json`), with postseason keys removed and the four rating columns swapped for the arm's states.
- **Fit:** `heads._fit_one` with α = 10 and floor = 1e-6, per target (margin and total), on seasons before the validation season.
- **Calibration variance:** `evaluation._calibration_variance` on the same regular-season frame.
- **F1-C** adds P3's `FCS` indicator (either side FCS/other) to the six features. Nothing else changes.

### 2.4 Postseason dependency audit (non-scoring)

Record whether postseason possessions contribute to the inherited inputs:

1. V5 terminal adjusted values;
2. the previous-season standardization (`possession_ratings.standardization`);
3. V5 carryover priors;
4. the non-offense offsets.

**Rule declared now:**

- *Previous-season* postseason information is available before the season's first cutoff and is shared identically by V5-RS and every F1 arm. It is permitted and disclosed.
- Any *same-season* postseason contribution to an input used before that season's postseason stops the run.
- F1's own observations and `σ̂²` fits use regular-season games only.

## 3. Mathematical specification

### 3.1 Inputs

F1 uses the Operational V5 lineage inputs of `v5-intended-update-corrected-w5-r1`: raw PPP observations (`numerator`, `denominator`, `coverage_status`), certified priors (`prior_mean`, `prior_variance` in z units) and the terminal table. These are the corrected rebuild `6a-rebuild-w5-20261007-r2` parents.

- The preflight pins them.
- If any one is not available from already-pinned local sources, stop and return to the owner (§15, open decision).

### 3.2 Observations: each possession set counted once

Observations are the rows that pass `usable_ppp_mask`. For each game g and offense team i facing defense j there is exactly one observation: `y_g = numerator / denominator` (points per usable possession) with `n_g = denominator`.

The matching defense row for j is a **mirror check only**: same game, same possessions, equal numerator and denominator. Any mismatch fails the preflight.

### 3.3 Observation equation

```text
y_g = μ_s + o_i − d_j + h_s · v_g + ε_g,      Var(ε_g) = σ²_s / n_g
```

| Symbol | Meaning and sign | Units |
|---|---|---|
| `μ_s` | Baseline scoring environment: an average offense against an average defense at a neutral site | points/possession |
| `o_i` | Offensive strength; higher is better | points/possession |
| `d_j` | Defensive strength as points **prevented**; higher is better; enters with a minus sign | points/possession |
| `h_s` | Venue effect per possession for the hosting offense | points/possession |
| `v_g` | +1 when i hosts, −1 when j hosts, 0 at a neutral site | — |
| `σ²_s` | Variance of a single possession's outcome (§4) | (pts/poss)² · possession |

`v_g` comes from the pinned neutral-site stage (`success_rate_ridge.load_neutral`). The hosting team comes from the frame.

### 3.4 Venue neutrality and no double adjustment (decision 4)

- `o` and `d` are **venue-neutral**: `h_s` is estimated separately, and the rating states passed to the bridge exclude it (§3.8).
- The forecast's venue effect comes **only** from the bridge: its intercept and its `home_host`/`venue_unknown` features, used exactly as the pinned frame provides them. The preflight records whether those features vary.
- `h_s` is never added to bridge inputs or to reported ratings.

Tests:

- a balanced synthetic schedule with a pure home effect matches the analytical penalized solution (Amendment 1, item 3);
- a state frame with `h_s` added is rejected by an explicit check: states must equal the venue-free transform of `θ`.

### 3.5 Evidence cutoffs (game-specific)

For a target game at kickoff `t`, the evidence set is every regular-season observation with `source_week < target_week`, `kickoff + 6h ≤ t`, and `game_id ≠ target`, which is V5's intended-update rule.

- Solves are reused only between games with the same solve key (Amendment 1, item 2). An identical evidence set alone is not enough.
- Recency age `a_g = target_week − source_week`, in weeks, counted within the season only.
- **Weight:** `W_g = n_g · γ^(a_g) · w_fcs`, with `w_fcs = 1` fixed.

### 3.6 Priors and regularization (correction B)

Minimize:

```text
Σ_g W_g (y_g − x_gᵀθ)²
  + Σ_t,r (k_r / v0_t,r)(θ_t,r − m_t,r)²
  + κ_μ (μ_s − m_μ)²
  + κ_h (h_s − m_h)²
```

**Interpretation of `k_r / v0`.** This is the **effective prior exposure**, in possessions: the prior counts as `k_r / v0` possessions of evidence, about `k_r / (11.5 · v0)` games. `k_r` is a **tunable generalization of V5's prior strength**. In V5 each possession adds `1/8` to the z precision, which corresponds to `k = 8`.

**Implied working prior variance.** In a Gaussian reading, the penalty corresponds to a prior variance of `τ²_t,r = σ²_s · v0_t,r / k_r`, in PPP². V5's own z-model implies `s_r² · v0` with per-possession noise of `8 s_r²`. The two coincide only when `σ²_s / k_r = s_r²`, i.e. when `k_r = σ²_s / s_r²`.

So F1 keeps V5's **prior means** and **relative** prior precisions (through `v0`). It does **not** claim to preserve V5's priors probabilistically once `k` is tuned independently. `τ / (s · √v0)` is reported by season and unit as a diagnostic.

**Prior means in PPP**, from z, using the previous season's point-in-time centre `c` and scale `s`:

```text
m_o,i = c_off,s + s_off,s · z0_i,off − m_μ
m_d,j = m_μ − c_def,s + s_def,s · z0_j,def
m_μ   = c_off,s
m_h   = previous season's regular-season end-of-season ĥ
κ_μ   = 2,000 possessions (fixed)
κ_h   = 1,000 possessions (fixed)
```

Every parameter has a finite prior, so `A = XᵀWX + Λ` is symmetric positive definite and `θ̂ = A⁻¹(XᵀWy + Λm)`. It is solved by Cholesky, with a dense `lstsq` reference in tests. **Point estimates do not depend on `σ²`.**

**2015 initialization.** No earlier development season exists. `standardization` falls back to (c, s) = (0, 1), and V5's 2015 priors are its no-predecessor fallbacks. F1 therefore sets, for 2015 only:

- `κ_μ = 0`: μ is identified through the priors on o and d;
- `m_h = 0`;
- o and d prior means of `s · z0` around μ.

At a 2015 cutoff with no evidence, the prior-only initialization of Amendment 1, item 1 applies.

2015 is warm-up only: it supplies bridge-training rows and is never scored or tuned on.

### 3.7 Arms, priors and cold starts

| Arm | Prior `(z0, v0)` and FCS treatment | Bridge |
|---|---|---|
| **F1-A** | Operational V5 certified priors for every team-unit, including V5's own fallbacks for teams without a predecessor and for FCS teams. No other cold-start rule is needed | RS (§2.3) |
| **F1-B** | Tiered prior (below). All FCS/other teams in a season share one parameter per unit, `FCS_COMPOSITE` | RS |
| **F1-C** | F1-B's states, **frozen bit for bit** at F1-B's selected hyperparameters per season | RS + `FCS` |

**Tiered prior (F1-B), in z units:**

```text
z0 = μ_tier(s),r + ρ_r^gap · (z_term,s−gap − μ_tier(s−gap),r)
```

- Tiers are P4, G5 and FCS/other, from `replay_frozen_p3._tier` and its pinned CFBD team files. The 2019→2021 gap is 2.
- **Learning:** least squares on season pairs ending before s, separately by unit.
  - Bounds: `ρ_r` is clipped to [0, 1]; `v0` is the residual variance per tier and unit, clipped to [0.05, 2.0].
  - A tier with fewer than 10 team pairs uses `ρ` and `v0` pooled across FBS tiers.
  - Fewer than two season pairs (seasons 2015–2018 under Amendment 2, which excludes 2015 from tier learning): F1-B uses F1-A's priors for individual teams.
- **FCS_COMPOSITE:**
  - prior mean `μ_FCS,r`, the learned tier mean (in 2015–2018, the mean of that season's V5 FCS priors);
  - prior variance = the across-season variance of FCS mean terminal z, from at least 3 earlier seasons; otherwise 0.25; clipped to [0.05, 2.0];
  - no carryover predecessor.
- **Membership transitions:** a team carries its deviation from its **previous** tier mean onto its **current** tier mean. A team leaving FCS/other uses its own terminal z if V5 has one. Otherwise it is a cold start.
- **Cold starts:** an FBS team with no predecessor gets `(μ_tier, v0_tier)`. The FCS composite is never a cold start.

### 3.8 Centering and transformation to bridge inputs

**Reported point-scale components**, centred on the contemporaneous FBS teams. Forecasts are unaffected.

```text
O_i = o_i − mean_FBS(o)
D_j = d_j − mean_FBS(d)
μ'  = μ_s + mean_FBS(o) − mean_FBS(d)
R   = O + D
```

**Bridge inputs**, in V5's quality-signed z semantics (uncentred, against an average opponent, venue-free):

```text
z_off,i = (μ_s + o_i − c_off,s) / s_off,s
z_def,j = −((μ_s − d_j) − c_def,s) / s_def,s
```

## 4. Uncertainty (correction C)

**Assumptions:**

- independent possessions;
- `Var(ε_g) = σ²_s / n_g`;
- a Gaussian working prior with variance `τ²` (§3.6);
- fixed hyperparameters;
- a correct linear model.

Decay weights (γ < 1) break the likelihood reading. Everything below is therefore a **working covariance**, not an exact posterior.

**Residual variance.** Fit at γ = 1 to the previous season's regular-season end-of-season solve. Write the augmented system with rows `√n_g x_g` and prior pseudo-rows. Let `H` be the hat matrix of the data rows within the augmented fit, and `N` the number of data rows. Then:

```text
σ̂²_s = Σ_g n_g r_g² / (N − tr(2H − HHᵀ))
```

- The denominator is the standard residual degrees of freedom for a linear smoother.
- Floor: 1.0 (pts/poss)²·possession. Hitting the floor is recorded.
- 2015 uses its own end-of-season fit, flagged as **not point-in-time and warm-up only**. 2015 working covariances enter no diagnostic.

**Working covariance and propagation:**

- `Σ_θ = σ̂²_s · A⁻¹ (XᵀW D⁻¹ W X + Λ) A⁻¹`, with `D = diag(n_g)`. The `Λ` term carries the working prior's uncertainty. At γ = 1, `W = D` and this reduces to `σ̂²_s A⁻¹`.
- The end-of-season solve behind `σ̂²_s` and `m_h` uses the same `(k_off, k_def)` as the configuration it serves.
- All derived quantities are linear in `θ`, so with `L` the matching linear map, `Cov = L Σ_θ Lᵀ`. This includes μ's covariance with o and d:
  - centred `O`, `D` and `R`;
  - `z_off` and `z_def`;
  - the rating difference of a game.

**Two kinds of uncertainty:**

- *Latent rating uncertainty* is the diagonal of those covariances, reported in PPP and z.
- *Game prediction uncertainty* stays the bridge's earlier-only calibration variance, unchanged. F5 owns predictive distributions.

**Convergence diagnostic.** Comparing a cutoff's ±1.645 working SD with the season-end estimate is labelled a **convergence diagnostic**. Formal uncertainty validation is deferred to Phase C.

## 5. Hyperparameters (decision 3)

| Item | Value |
|---|---|
| Grid | `k_off`, `k_def` ∈ {8, 16, 32, 64, 128}; `γ` ∈ {1.00, 0.98, 0.95} per week. **75 configurations** per independently tuned arm (A, B, P-A, P-B). Effective prior exposure at v0 = 1 is about 0.7 to 11 games |
| Fixed | `κ_μ = 2,000` (0 in 2015), `κ_h = 1,000`, `w_fcs = 1`, bridge α = 10 |
| Folds for scored season S | V ∈ {2018, 2019, 2021} ∪ {2022 … S−1}. For each configuration: states for every season ≤ V; RS bridge fit on seasons < V; score V |
| Objective | FBS-vs-FBS regular-season margin MAE, pooled over all fold games, each game weighted equally |
| Tie-break | Configurations within 0.5% of the best (V5's `select_inner_alpha` tolerance); then the largest γ, the largest `k_def`, the largest `k_off`; then lexicographic order of the configuration ID |
| Bridge-training states | Scored season S uses its selected configuration for every season ≤ S |
| Not tuned | F1-C and P-C reuse B's selections. Diagnostics (§9) reuse A's or B's selections |
| Compute budget | 2 h wall time for the full look on the local machine. The preflight times it on synthetic targets (§10). Exceeding it means no declaration; return to the owner |

## 6. Negative controls (correction D, decision 1)

Every control uses the seed `default_rng([20261215, season, week, step])` and one realization. A and B controls re-tune over the identical grid.

| Control | What is permuted | What stays the same | What changes | Null hypothesis |
|---|---|---|---|---|
| **P-A** | Opponent labels, among observations of the same (season, evidence week, opponent stratum FBS or FCS/other), with no self-pairing | Each offense's `y`, `n`, week, venue sign and prior. Each defense's number of appearances per week and stratum. Each defense's prior | Each defense's history of faced `y` values, and the schedule graph that links teams | Real opponent identities add nothing to the joint estimator |
| **P-B** | P4/G5 labels among FBS teams within each season (counts kept), then carryover `z_term` among teams within each permuted tier | The prior's distribution by tier; FCS_COMPOSITE | The team-to-prior link | Team-specific tier membership and carryover add nothing beyond the prior's distribution |
| **P-C** | The `FCS` indicator, across games within each (season, week) | The count of FCS games per week | Which games carry it | The bridge gains from extra capacity, not from population information |

**Infeasible permutations.** Redraw up to 1,000 times on the same RNG stream. If a stratum still cannot be permuted (size below 2, or no derangement possible), leave it unpermuted and record its count. If more than 5% of a control's observations stay unpermuted, stop before declaration.

**Two distinct control outcomes:**

1. **Control beats its comparator → integrity pause.** The control's gain over the preceding comparator (V5-RS for P-A, A for P-B, B for P-C) is ≥ δ, with Holm p < 0.05 among the three controls and block 95% lower bound > 0. The **whole family pauses**: no F1 arm survives on this look, step results are recorded, and only a dated owner decision can follow. A pause from P-A means the design could not separate joint opponent adjustment from other sources of gain. **No gain is automatically attributed to prior anchoring.**
2. **Control matches the real arm.** The real arm fails to beat its own control head to head (block 95% lower bound ≤ 0). That arm cannot be Retained, because its mechanism is not demonstrated. This is not a pause.

**Protocol restrictions kept.** Each control is also run through the protocol's V5 adoption rule. A control that clears it puts a flag on the family, and the family then supports no adoption claim (protocol Amendment 16). All other existing protocol adoption restrictions apply unchanged.

**Diagnostic-only decompositions** (same look; outside Holm, eligibility and selection; no selection route):

- **Independent shrinkage estimator (ISE).** Each team-unit is estimated separately against an average opponent, with no opponent adjustment: `o_i = (k_off/v0 · m_o,i + Σ W_g (y_g − m_μ − m_h v_g)) / (k_off/v0 + Σ W_g)`, and the mirror for `d`. It uses A's priors, exposure, decay and selected configuration. Report ISE − V5-RS (shrinkage) and A − ISE (the increment from joint opponent adjustment), with paired intervals.
- **F1-B pieces.** B1 = A + learned `ρ`; B2 = B1 + tier means; B = B2 + FCS_COMPOSITE. Each uses B's selected configuration and is reported on FBS-vs-FBS and FBS-vs-FCS.

## 7. Decisions (decisions 2 and 5)

### 7.1 Primary metric

FBS-vs-FBS regular-season margin MAE gain, 2022–2025, using a paired season/week block bootstrap: B = 2,000, seed `20260928`, one index matrix shared by every comparison. One-sided `p = (1 + #{g* ≤ 0}) / (B + 1)`.

### 7.2 Step comparisons and thresholds

Practical thresholds are independent of the MDE. The MDE only labels detectability and exploratory status.

| Step | Comparator | Overall δ | Early δ_E |
|---|---|---|---|
| A | V5-RS | 0.15 | 0.30 |
| B | A | 0.10 | 0.15 |
| C | B | 0.05 | 0.10 |

**Holm families:**

- the six hypotheses {overall, early} × {A, B, C};
- separately, the three controls.

### 7.3 Early-season rule

The early window is calendar Weeks 0–4, FBS-vs-FBS.

- **Early non-inferiority:** early block 95% lower bound > −0.20.
- **Meaningful early improvement:** early gain ≥ δ_E, with early Holm p < 0.05 and lower bound > 0.
- **Early-season specialist:** the overall step is not Retain, but the arm shows meaningful early improvement, overall lower bound > −0.05 and team-score lower bound > −0.05. A specialist is never a survivor. It may be used later only for early weeks, under its own declaration.

Reporting bands:

- calendar weeks 0–1, 2, 3, 4, 5–8, 9+
- prior FBS games, `min(home, away)`: 0, 1, 2–3, 4–5, 6–7, 8+

### 7.4 Step outcomes (applied in order)

| Outcome | Rule |
|---|---|
| Paused (family) | §6 outcome 1 |
| Close | Overall upper bound < δ, and not an early specialist |
| Retain | Gain ≥ δ; Holm p < 0.05; lower bound > 0; beats its control head to head; early non-inferiority; pooled team-score gain ≥ −0.05 and pooled total gain ≥ −0.10 (point estimates, Amendment 2; bounds reported, not decisive); no season's margin gain below −0.20 (point estimate) |
| Early specialist | §7.3 |
| Inconclusive | Everything else |

### 7.5 Joint power

The twelve season-by-metric checks were replaced by four per-season margin protections plus pooled non-inferiority for team score and total. A rough check showed that the twelve checks would reject a genuinely good arm about 45% of the time.

The preflight simulates the joint Retain pass probability at a true gain of δ, using proxy paired differences: V5 against P3 for margin, and V5 against R0 for team score and total. The owner reviews it before any declaration. Thresholds change only by a dated amendment made before the declaration.

## 8. Survivor rule (correction F)

- **Integrity pause:** any §6 outcome 1 stops **all** arms.
- **Cumulative secondary check (Amendment 2, Policy B+):** every eligible arm also needs a cumulative team-score gain ≥ −0.05 and a cumulative total gain ≥ −0.10 over Operational V5 (point estimates, inclusive; bounds reported). A step can be Retain while its package is ineligible.
- **Eligibility of B:** B is eligible when (1) step B is Retain, (2) its cumulative margin gain over **Operational V5** is ≥ 0.15 with lower bound > 0, and (3) its cumulative early lower bound over Operational V5 is > −0.20. This holds **even if step A is Close or Inconclusive**. A Close for A closes only A's standalone formulation.
- **Eligibility of A:** step A is Retain, plus the same cumulative conditions (2) and (3).
- **Eligibility of C:** **B is eligible**, step C is Retain, the cumulative conditions hold, and C beats B (lower bound > 0).
- **Survivor:** the largest eligible arm. If none is eligible, there is no survivor.
- **No implied credit:** no predictive value is attributed to a component whose own step was not Retained.
- **Attribution, reported separately:**
  - estimator: A − V5-RS and B − A, same RS bridge;
  - bridge: C − B, same states;
  - descriptive cross-check: V5-RS states with the C bridge, against V5-RS.
- **Status:** all of this is exploratory and outside Holm.
- **Output:** the survivor's estimator becomes a Phase C input: `O`, `D`, `μ'`, `ĥ` and the working covariance per FBS team at each cutoff.

## 9. Diagnostics (same look, outside selection)

- **Frozen priors-only arms:** V5 priors and F1-B tiered priors (states equal the prior, with no evidence), through the RS bridge.
- **Incremental value of updates:** each arm against its own priors-only arm, by prior-games band.
- **Decompositions:** ISE and B1/B2 (§6).
- **Comparators:** P3 head to head; Operational V5 and R0 for team score and total.
- **Stability:** week-to-week change in `R` and rank churn. **Prior-weight proxy** `(k/v0) / (k/v0 + Σ W)` by cutoff, labelled a **diagnostic proxy**, since the joint solve couples parameters.
- **Fit quality:** the selected configuration and fold-MAE surface per scored season; `σ̂²`; `τ / (s√v0)`; the convergence diagnostic (§4).
- **Other:** FBS-vs-FCS slice; signed bias by home and away; per-season tables; SPA (V5-RS benchmark) and MCS over V5-RS, A, B and C.

## 10. Preflight: non-scoring boundary (correction E)

The preflight runs only after it is approved (§14). It fits **no** candidate on evaluation-season outcomes. It produces **no** candidate tuning, selected configuration, evaluation forecast or candidate metric; those belong to the declared look.

**Permitted:**

- **Pins:** every input hash, including the Operational V5 lineage, neutral-site stage, CFBD team files, postseason list and rebuild feature frame.
- **Benchmark reproduction:** frozen V5 against the full-population common bridge (1e-9); V5-RS against Operational V5 (1e-9); the composed RS bridge against `replay_frozen_p3` "baseline" (1e-12).
- **Postseason audit** (§2.4).
- **Input structure:** the mirror check; coverage of tiers, FCS/other and cold starts; evidence-set grouping counts; the unpermuted-stratum counts the controls would produce. These counts use only schedule and membership.
- **Identities on priors only:** with `k → ∞` and no evidence, states reproduce each arm's prior z within 1e-12; the z ↔ PPP round trip is the identity.
- **Synthetic-target runs:** the full grid, controls and bridge are executed on **synthetic `y` and synthetic outcomes** with the real schedule and exposure structure. They give timing against the 2 h budget and an end-to-end execution-path test.
- **Deterministic synthetic sign checks** replace any correlation with V5: a better synthetic offense or defense must have larger quality-signed z, and venue must load on `h` only.
- **Proxy power and joint pass probability** (§7.5), from already-examined saved forecasts.
- **Rerun:** a second run gives byte-identical receipts.

**Receipts and telemetry are kept separate:**

- *Deterministic receipts* (hashed; byte-identical on rerun): pins, parity, audit, structure, identities, synthetic-run outputs, power.
- *Runtime telemetry* (`telemetry.json`, never hashed or compared): wall times, host, library versions, timestamps.

## 11. Implementation scope (later, after approval)

**Write set (new files only):**

- `src/cks_picks_cfb/ratings_lab/joint_solver.py`: solver, evidence grouping, tiered prior, z/PPP maps, working covariance, ISE
- `scripts/research/f1_rating_solver.py`: `preflight → declare → score → report`
- `conf/research/offseason_2027/f1_rating_solver.json`
- `tests/ratings_lab/test_f1_rating_solver.py`

Then this contract's Results, the roadmap, the exposure table and the plan index.

**No edits** to existing modules, including `evaluation.py`, `heads.py`, `priors.py`, `v5_control.py`, `replay_frozen_p3.py` and earlier runners, nor to `src/cks_picks_cfb/season/`, Neon or `web/`.

**Reuse:** `heads._fit_one`; `evaluation._calibration_variance` and `common_bridge_predictions` (frozen-V5 receipt only); `replay_frozen_p3` (`_tier`, frame recipe, `replay`); `possession_ratings.standardization`; `possession_intended_update.usable_ppp_mask`; `success_rate_ridge.load_neutral`; `ratings_lab` (`ledger`, `multiple_comparisons`, `stages`, `scoring`); `repeatable_signals.holm`.

**Tests:** every §10 check; evidence-set grouping; age weighting; the tier fallbacks and bounds; membership transitions; FCS composite; 2015 initialization; the residual-variance denominator against a brute-force smoother; covariance propagation against Monte Carlo; control invariants and infeasible fallbacks; every outcome, specialist and survivor branch, including the integrity pause and "A closes, B qualifies"; 2020, postseason and 2026 refused; a second look refused.

## 12. Validation and stop gates

- Focused tests, `make check`, `git diff --check`, `uv run mkdocs build --strict`.
- Any of the following means no declaration; report to the owner:
  - a parity, hash, audit, mirror or identity failure;
  - more than 5% of a control left unpermuted;
  - exceeding the budget;
  - an unavailable lineage input.
- Changes to arms, grid, thresholds, population or controls return to planning.

## 13. Definition of done (for the eventual look)

- Receipts are identical on rerun.
- One registered look: family `v6_f1_solver`, expected ledger look 9. Looks 1–8 are untouched.
- Every step and control has an outcome.
- A survivor or no-survivor is recorded, with estimator and bridge attribution.
- Results, roadmap, exposure table and plan index are updated.
- No change to Production, Neon, V5 bundles or public predictions.

## 14. Approvals still required (in order)

1. This contract → **Approved**, which authorizes implementation and the non-scoring preflight only.
2. Owner review of the preflight, including joint power (§7.5). Any threshold change is made by dated amendment.
3. Declaration and scoring of look 9. **Approved 2026-12-17 and executed.**

## 15. Owner decisions recorded (2026-12-15)

1. Keep the integrity pause for passing controls. P-A is interpreted as in §6. There is no automatic attribution to prior anchoring.
2. Accept δ and δ_E, pooled non-inferiority and the per-season margin protections. Practical significance is independent of the MDE. Joint power is reviewed before scoring.
3. The grid is `k` ∈ {8, 16, 32, 64, 128} × three γ values, giving 75 configurations within the compute budget.
4. Venue stays in the solver. Ratings are venue-neutral, and double adjustment is explicitly prevented (§3.4).
5. Keep the six-hypothesis Holm family.

**Decided 2026-12-16:** the one-time read-only mirror of missing Operational V5 lineage inputs from Preview R2 is authorized, on the terms in Amendment 1, item 4.

## Amendment 1 (2026-12-16): implementation clarifications

Recorded before any code, on the owner's approval. Arms, controls, thresholds, grid, population, statistical rules and survivor requirements are unchanged.

### 1. 2015 initialization (§3.6)

With `κ_μ = 0` and no observations, `μ_2015` is unidentified and the normal matrix is singular.

- **When:** a 2015 cutoff whose evidence set is empty. No solve is run.
- **Intercept fallback:** `μ_2015 = c_off,2015 = 0`, the centre of the `standardization` no-predecessor fallback (c, s) = (0, 1).
- **Other parameters:** prior means, which with that intercept are `o_i = z0_i,off`, `d_j = z0_j,def` and `h = 0`. The §3.8 transform then returns each prior z exactly.
- **Working covariance:** undefined and recorded as null at this cutoff. 2015 covariances already enter no diagnostic.
- **With evidence:** the normal solver is used from the first observation; the priors on o, d and h then identify μ.
- **Tests:** first-cutoff states equal the prior z within 1e-12; adding or changing any observation not yet available at that cutoff leaves them byte-identical.

### 2. Solve reuse (§3.5)

Identical evidence sets give different weighted systems when target weeks differ and γ < 1. The solve or cache key is (target season, target week, configuration, prior identity, control identity, evidence identity).

- **Test:** consecutive target weeks with identical evidence are solved separately, and each matches a direct uncached solve. With γ < 1 their weighted systems differ.

### 3. Venue recovery (§3.4)

The penalties shrink `h`, `o` and `d`, so exact recovery of a synthetic `h` is not required.

- **Recovery test:** on a balanced synthetic schedule of equal-strength teams with a pure home effect, the solver matches the analytical penalized solution, computed independently in the test.
- **Exclusion test:** rating states are built without `h` and equal the venue-free transform of θ.
- **No double application:** venue reaches a forecast only through the bridge's own intercept and `home_host`/`venue_unknown` features; `ĥ` is never a bridge input.

### 4. Lineage mirror (§3.1, §10)

A one-time **read-only** mirror from Preview R2 is authorized for Operational V5 lineage inputs that are missing locally.

- Check local availability first and retrieve only what is missing, from the existing pinned lineage.
- Verify parent manifests and SHA-256 hashes, preserve existing artifacts and write only to the configured local research lab.
- Record the retrieval in the preflight receipts.
- No Production access, remote writes, new datasets or 2026 research inputs.
- If lineage or integrity cannot be established, stop.

## Amendment 2 (Approved 2026-12-16): 2015 tier-learning correction and secondary protections

**Status: Approved (2026-12-16),** with Policy B+ (item 3). The subsections below the adoption record keep the text as reviewed, including the evidence gathered while it was a Draft.

### Adoption record (2026-12-16)

The owner approved Amendment 2 and selected **Policy B+ for exploratory advancement**, as an explicit owner judgment:

- The pre-declared recommendation criterion stays as written below. B+ **did not meet** its cost condition: 5.2 points of clean-survivor probability against a limit of 5, in one exact scenario (a miss of 0.2 points).
- The owner accepts that miss in exchange for reducing the worst harmful-survivor probability from 24.4% to 2.1% (exact replay).
- The owner also acknowledges the larger approximate costs where only one step improves: up to 11.9 points, with 17 of 256 unchanged-secondary cells above 5 points.
- B+ permits exploratory advancement only. It establishes no non-inferiority on team score or total and changes no production adoption rule.

Authorized: implementation and the full non-scoring preflight. Not authorized: declaration, scoring or look 9.

**Superseded for scoring (2026-12-17):** the owner approved declaration and one scoring look (approval 3), and accepted the exact inclusive cumulative comparisons in place of the simulation's `1e-12` tolerance.

### Approval record (2026-12-16)

The owner independently reviewed this amendment, accepted its evidence and approved:

1. excluding 2015, and only 2015, from F1-B tier learning (item 1);
2. the P-B reading (item 2);
3. the numerical-warning finding (evidence D), with the requirement that future runs keep their finite-value checks and warning monitoring;
4. leaving venue, thresholds, the early-season rules, the Holm families, the season protections, the controls and the adoption rules unchanged.

The owner favours Policy B over Policy A, but asked for one last, bounded, non-scoring comparison with Policy B+ and two input-only diagnostics before adopting a policy.

### Policy B+ comparison (declared before its results)

**Policy B+** is analysis-only. Retain outcomes equal Policy B's, including the early-specialist rule and the pause. Eligibility adds two point estimates against Operational V5: cumulative team-score gain ≥ −0.05 and cumulative total gain ≥ −0.10, both inclusive. The cumulative bounds are reported, not decisive. C still requires B to be eligible. A step can be Retain while its package is ineligible. V5-RS equals Operational V5, so B+ cannot differ from B for arm A.

**Recommendation rule.** Recommend B+ if, in the exact decision-rule replay, it at least halves the worst probability of a survivor whose cumulative deterioration is beyond the limits, and costs no more than 5 points of clean-survivor probability (a survivor beyond neither limit, step or cumulative) in any cell with unchanged secondaries. Otherwise, set out the trade-off and give a judgment. The approximation grid is reported beside it.

### 1. 2015 tier-learning correction (direction approved)

2015 standardizes with (c, s) = (0, 1), so its terminal "z" is raw points per possession ([2015 warm-up investigation](#2015-warm-up-investigation)).

**Change:** 2015 terminal values are excluded from the tier means, the carryover ρ, the residual variance `v0` and the FCS composite variance, for F1-B, its decompositions B1 and B2, and the control P-B.

**Unchanged:** the V5 reproduction, V5-RS, bridge training (2015 rows stay) and F1-A's priors.

**Consequences:**

- The first two usable season pairs end at 2018, so individual teams use V5 priors **through 2018**. §3.7's "seasons 2015–2017" becomes 2015–2018.
- F1-A and F1-B therefore have identical individual FBS preseason priors through 2018. Their **estimated ratings can still differ before 2019**, because F1-B pools FCS opponents into `FCS_COMPOSITE` and the joint opponent graph propagates that difference.
- The FCS composite variance is the 0.25 default through 2018.
- The 2016–2018 FCS composite means still come from V5 priors, which inherit part of the 2015 scale. The correction does not remove that channel.
- **From 2019 to 2025 the FCS composite variance sits at the 0.05 floor** for both units, against 0.33–1.71 with 2015 included ([evidence](#a-tier-sensitivity)). The composite prior becomes much tighter. This was found by the analysis below and was not anticipated when the direction was approved.

### 2. P-B reading (ratified)

Each tier's joint set of priors is preserved and the team-to-prior link is broken: the P4/G5 labels are shuffled, then each real tier's priors are dealt among the teams now carrying its label. In force now; the implementation already does this.

### 3. Secondary protections (Policy B+ adopted)

| | Policy A (current §7.4) | Policy B |
|---|---|---|
| Primary margin rules and controls | As §7.4 | Same |
| Team-score gain | Block 95% lower bound > −0.05 | Point estimate ≥ −0.05 |
| Total gain | Block 95% lower bound > −0.10 | Point estimate ≥ −0.10 |
| Bounds | Reported and decisive | Still reported, not decisive |

- Policy B would permit **exploratory advancement only**. It establishes no non-inferiority on team score or total and changes no production adoption rule.
- The early-season specialist rule (§7.3) is left as it is, including its team-score bound.
- **Policy B+** is Policy B plus the cumulative eligibility check declared above.
- **Decided 2026-12-16: B+ adopted** (adoption record above).

### 4. Control reporting

Each control reports the number of units whose assignment actually changed beside the number eligible and unpermuted. The 5% stop keeps its current definition (§6).

### 5. Limitations and process

- **The bridge has no venue signal** (`home_host` is constant and `venue_unknown` is always true in the pinned frame). It is left unchanged here and carried to later V6 forecast work.
- Unchanged: the margin thresholds δ and δ_E, the Holm families, the early-season rules, the per-season protections, the control requirements and cumulative eligibility.
- An approved change to code or thresholds needs a fresh deterministic preflight and a new receipt set before any declaration.

### Evidence (non-scoring)

| Item | Value |
|---|---|
| Script | `scripts/research/f1_amendment2_analysis.py`, commit `cf5f8f509401` |
| Stage | `ratings-lab/v1/runs/f1-amendment2-analysis-cf5f8f509401/analysis.json` |
| Stage SHA-256 | `d60d3a1f5c5691bee6b5aa3b2f4a9003a2c313aaaf3c5b89fcf884ff5cef5232` |
| Rerun | Every deterministic receipt byte-identical |

No candidate was fitted to a real outcome. The power analysis reuses saved V5, P3 and R0 forecasts that were already examined; the numerical check uses synthetic targets. The ledger still has 8 looks.

#### A. Tier sensitivity

Learned values for 2022: all seasons → without 2015 → without 2015 and 2016.

| Unit and tier | Carryover ρ | Prior variance v0 | Tier mean |
|---|---|---|---|
| Offense P4 | 0.22 → 0.62 → 0.65 | 0.47 → 0.33 → 0.36 | 1.03 → 0.77 → 0.78 |
| Offense G5 | 0.23 → 0.49 → 0.55 | 0.45 → 0.33 → 0.33 | 0.49 → 0.23 → 0.21 |
| Defense P4 | 0.06 → 0.61 → 0.65 | 0.42 → 0.18 → 0.17 | 0.33 → 0.75 → 0.75 |
| Defense G5 | 0.01 → 0.57 → 0.57 | 0.42 → 0.20 → 0.21 | −0.17 → 0.24 → 0.25 |

| FCS composite, offense / defense | 2018 | 2019 | 2022 | 2025 |
|---|---|---|---|---|
| Variance, all seasons | 0.71 / 1.71 | 0.57 / 1.37 | 0.47 / 1.04 | 0.33 / 0.73 |
| Variance, without 2015 | 0.25 / 0.25 | 0.05 / 0.05 | 0.05 / 0.05 | 0.05 / 0.05 |
| Mean, all seasons | −0.15 / −1.62 | −0.27 / −1.45 | −0.48 / −1.21 | −0.56 / −1.08 |
| Mean, without 2015 | −0.35 / −0.33 | −0.69 / −0.82 | −0.76 / −0.79 | −0.74 / −0.80 |

Excluding 2016 as well changes later seasons little and extends the V5-prior fallback through 2019. The recommendation stays **exclude 2015 only**.

#### B. Joint power, Policies A and B

**Method.** Each simulated dataset resamples season-week blocks within season. Every model has a per-game margin, team-score and total loss, so comparisons over controls and over Operational V5 are consistent by construction. Each step and control adds the proxy differences with its own random block sign. The figures below come from the **exact decision-rule replay** (real block bootstrap, Holm, pause, step, eligibility and survivor functions; 2,000–4,000 datasets per cell) for all three steps improving together. The full grid uses a faster normal approximation and is in the stage receipts.

Retain probability for A / B / C, in percent:

| Proxy variability | True margin gain | Secondary effect per step | Policy A | Policy B |
|---|---|---|---|---|
| 100% | 1× δ | unchanged | 0.5 / 0.1 / 0.0 | 8.3 / 3.7 / 1.0 |
| 100% | 2× δ | unchanged | 2.5 / 1.1 / 0.1 | 31.1 / 16.4 / 4.0 |
| 100% | 2× δ | at the limits | 0.2 / 0.0 / 0.0 | 12.4 / 6.6 / 1.6 |
| 100% | 2× δ | beyond (−0.10, −0.20) | 0.0 / 0.0 / 0.0 | 1.7 / 0.8 / 0.1 |
| 50% | 1× δ | unchanged | 11.1 / 8.0 / 2.3 | 37.4 / 27.3 / 7.6 |
| 50% | 2× δ | unchanged | 29.2 / 24.1 / 10.0 | 88.1 / 75.6 / 33.0 |

- At 100% variability, 2× δ and unchanged secondaries, B minus A (paired, 95%) is +28.5 points for A [27.1, 29.9], +15.3 for B [14.2, 16.4] and +3.9 for C [3.3, 4.5].
- In that cell, step A fails the Policy A team-score bound in 86% of datasets and the total bound in 77%. Under B these are 21% and 13%, and early non-inferiority (42%) and the control head-to-head (28%) become the largest blockers.
- **Survivor** in that cell: none in 96.5% of datasets under A and 60.6% under B.
- **False family pause** with all controls null: 6.1% at 100% variability and 2.9% at 50%; 0 when a control is identical to its comparator.
- The common-sign, identical-control and within-season-centring brackets move the 100%, 2× δ, unchanged Policy B retain probabilities within 30–37% (A), 15–23% (B) and 4–8% (C).

**Materially harmful candidates.** Largest probability, over the simulated cells, that an arm with that true secondary deterioration is eligible:

| Judged against | True deterioration | Policy A, exact / approximation | Policy B, exact / approximation |
|---|---|---|---|
| The preceding arm | at the limit | 0.7 / 0.6 | 31.1 / 34.4 |
| The preceding arm | beyond the limit | 0.0 / 0.2 | 2.1 / 11.2 |
| Operational V5, summed over steps | beyond the limit | 0.1 / 0.6 | 24.4 / 33.9 |

- A point-estimate test passes a candidate that sits exactly at the limit about half the time on each metric, so the "at the limit" row is expected.
- **The cumulative row is the main cost of Policy B.** The 24.4% case is arm B with both steps exactly at the limits: each step is within limits and the sum (team −0.10, total −0.20) is not. Neither policy checks cumulative secondary deterioration against Operational V5.
- The exact replay covers secondaries unchanged, at the limits and beyond (−0.10, −0.20). The improved, larger and one-metric-only cases are approximation only.

#### C. Control assignments

| Control | Unit | Eligible | Unpermuted | Assignment changed |
|---|---|---|---|---|
| P-A | offense observations | 16,374 | 31 | 16,123 |
| P-B, current tier priors | FBS team-seasons | 1,310 | 0 | 1,168 |
| P-B, without 2015 | FBS team-seasons | 1,310 | 0 | 1,168 |
| P-C | games | 8,520 | 9 | 1,484 |

P-C has 2,059 games in weeks where every game has the same FCS indicator, so eligibility overstates how much P-C can change: it moves 17% of games.

#### D. Numerical warnings

- The `matmul` divide-by-zero, overflow and invalid-value flags are consistent with spurious Apple Accelerate flags. Plain finite random matrices of shape 300×40×20 and larger raise the same three, with no difference from `einsum`.
- All rechecked operands and results were finite, and every product was within `n·eps·|A||B|` (worst 0.36 of the bound). Each warning site was rechecked on a sample of its executions, not all of them.
- 2,476 bridge ridge fits (whose warnings `heads._fit_one` hides) matched augmented least squares within 3.5e-13 points. 372 Cholesky solves matched within 2.7e-13.
- The forecast error bound, 4.4e-13 points, is far below the smallest selection margin (1.5e-4 MAE) and threshold margin (4.4e-4) in the synthetic look. No difference could change a selection or decision. No warning was suppressed, and no conclusion here is conditional on them.

#### E. Policy B+ against A and B

| Item | Value |
|---|---|
| Script | `scripts/research/f1_amendment2_analysis.py`, commit `9c482a4f2572` |
| Stage | `ratings-lab/v1/runs/f1-amendment2-analysis-9c482a4f2572/analysis.json` |
| Stage SHA-256 | `6fa32e66c47f1b0abdbd9b2f47b73b30eeb8316f9e653e2769a1975b7c6a9bba` |
| Rerun | Every deterministic receipt byte-identical |
| Regression against stage `…cf5f8f509401` | Every Policy A and B probability, `b_minus_a`, and the tier, control and numerics receipts are unchanged |

Same seed, datasets, 1,792 approximation cells and 36 exact cells. Figures below are from the exact replay, all three steps improving together, in percent, A / B / C. "No" is no survivor. "Harmful" is a survivor whose cumulative deterioration is beyond the limits. Retain is identical for B and B+.

| Variability, margin gain, secondaries | Policy | Retain | Eligible | Survivor | No | Harmful |
|---|---|---|---|---|---|---|
| 100%, 1× δ, unchanged | A | 0.5 / 0.1 / 0.0 | 0.5 / 0.1 / 0.0 | 0.5 / 0.1 / 0.0 | 99.4 | 0.0 |
| | B | 8.3 / 3.7 / 1.0 | 8.3 / 3.2 / 0.1 | 7.8 / 3.1 / 0.1 | 89.1 | 0.0 |
| | B+ | as B | 8.3 / 2.1 / 0.1 | 7.8 / 2.1 / 0.1 | 90.1 | 0.0 |
| 100%, 2× δ, unchanged | A | 2.5 / 1.1 / 0.1 | 2.5 / 1.0 / 0.0 | 2.5 / 1.0 / 0.0 | 96.5 | 0.0 |
| | B | 31.1 / 16.4 / 4.0 | 31.1 / 14.6 / 0.6 | 24.9 / 14.0 / 0.6 | 60.6 | 0.0 |
| | B+ | as B | 31.1 / 10.1 / 0.3 | 25.7 / 9.8 / 0.3 | 64.3 | 0.0 |
| 100%, 2× δ, at the limits | A | 0.2 / 0.0 / 0.0 | 0.2 / 0.0 / 0.0 | 0.2 / 0.0 / 0.0 | 99.8 | 0.0 |
| | B | 12.4 / 6.6 / 1.6 | 12.4 / 6.0 / 0.0 | 11.0 / 6.0 / 0.0 | 83.0 | 6.0 |
| | B+ | as B | 12.4 / 1.4 / 0.0 | 11.7 / 1.4 / 0.0 | 86.9 | 1.4 |
| 100%, 2× δ, beyond | A | 0.0 / 0.0 / 0.0 | 0.0 / 0.0 / 0.0 | 0.0 / 0.0 / 0.0 | 100.0 | 0.0 |
| | B | 1.7 / 0.8 / 0.1 | 1.7 / 0.7 / 0.0 | 1.7 / 0.7 / 0.0 | 97.6 | 2.4 |
| | B+ | as B | 1.7 / 0.0 / 0.0 | 1.7 / 0.0 / 0.0 | 98.3 | 1.7 |
| 50%, 1× δ, unchanged | A | 11.1 / 8.0 / 2.3 | 11.1 / 7.2 / 0.1 | 9.7 / 7.0 / 0.1 | 83.1 | 0.0 |
| | B | 37.4 / 27.3 / 7.6 | 37.4 / 25.1 / 2.5 | 27.1 / 22.6 / 2.5 | 47.9 | 0.0 |
| | B+ | as B | 37.4 / 21.8 / 1.8 | 28.2 / 19.9 / 1.8 | 50.0 | 0.0 |
| 50%, 2× δ, unchanged | A | 29.2 / 24.1 / 10.0 | 29.2 / 23.5 / 2.9 | 20.9 / 20.7 / 2.9 | 55.5 | 0.0 |
| | B | 88.1 / 75.6 / 33.0 | 88.1 / 74.4 / 26.7 | 19.5 / 47.7 / 26.7 | 6.2 | 0.0 |
| | B+ | as B | 88.1 / 65.3 / 20.1 | 25.6 / 45.2 / 20.1 | 9.1 | 0.0 |
| 50%, 2× δ, at the limits | A | 0.7 / 0.1 / 0.1 | 0.7 / 0.1 / 0.0 | 0.7 / 0.1 / 0.0 | 99.2 | 0.1 |
| | B | 31.1 / 24.9 / 10.2 | 31.1 / 24.4 / 2.7 | 22.9 / 21.7 / 2.7 | 52.7 | **24.4** |
| | B+ | as B | 31.1 / 1.4 / 0.1 | 29.8 / 1.4 / 0.1 | 68.8 | **1.4** |

Paired B+ minus B on the same datasets (percentage points, 95% interval):

| Cell | No survivor | Clean survivor | Harmful survivor |
|---|---|---|---|
| 100%, 2× δ, unchanged | +3.7 [3.1, 4.3] | −3.7 [−4.3, −3.1] | 0.0 |
| 50%, 2× δ, unchanged | +2.9 [2.2, 3.7] | −2.9 [−3.7, −2.2] | 0.0 |
| 100%, 2× δ, at the limits | +4.0 [3.1, 4.8] | +0.7 [0.3, 1.1] | −4.7 [−5.6, −3.7] |
| 50%, 2× δ, at the limits | +16.1 [14.4, 17.6] | +7.0 [5.8, 8.1] | −23.0 [−24.8, −21.1] |

A "clean" survivor is beyond neither limit, on its own step or summed. Where B+ rejects an arm B or C package at the limits, arm A often survives instead, so clean survivors go up.

**The declared rule, applied:**

| Condition | Result | Met |
|---|---|---|
| Worst harmful-survivor probability at least halved | 24.4% under B, 2.1% under B+ (exact); 33.9% and 11.3% (approximation) | Yes |
| Clean-survivor cost at most 5 points with unchanged secondaries | Worst of 15 exact cells 5.2 [4.2, 6.2] (48.2% to 43.0%); the other 14 are at most 3.7 | **No**, by 0.2 points |

- The one cell over 5 points is the identical-control bracket at 100% variability and 2× δ. Its interval includes 5.
- In the approximation grid, 17 of 256 unchanged-secondary cells exceed 5 points. The worst is 11.9 (only step B improving, 50% variability, 2× δ, common block sign). The exact replay does not cover single-step structures.
- B+ cannot help arm A, which supplies all of B+'s remaining worst cases: 2.1% (exact) and 11.3% (approximation, team score only beyond the limit).

#### F. FCS composite (input-only)

Without 2015, the composite variance is the 0.25 default through 2018 and the 0.05 floor from 2019, in both units. The unclipped historical variance from 2019 is 0.0035–0.017 over 3–8 seasons, so the floor, not the data, sets the value.

The declared reading (prior-weight proxy at the season's last cutoff, over k and γ): **no** season, unit or setting is effectively fixed (≥ 0.9; the maximum is 0.83). From 2019, 82 of 180 readings are prior-dominated (≥ 0.5): every k ≥ 64 (72), and k = 32 at γ = 0.95 in 10 of 12 season-units. None before 2019, and none with all seasons included. In 2022 the offense composite has 1,050 possessions by the last cutoff (570 weighted at γ = 0.95) against a prior exposure of k / 0.05, or 160–2,560.

So the composite is tight but not frozen: at k ≤ 16 the season's evidence outweighs the prior, and at k ≥ 64 the prior outweighs the evidence. The proxy is diagnostic only, because the joint solve couples parameters.

#### G. P-C (input-only)

| Quantity | Value |
|---|---|
| Original positive `FCS` indicators moved off their game | 742 of 1,144 (64.9%) |
| Mixed weeks that changed | 99 of 101 (of 152 weeks) |
| Positives in all-positive weeks | 0 |
| Changed games: observed / expected under a uniform within-week shuffle | 1,484 / 1,457.6 |

The "17% of games" in evidence C reflects how rare the indicator is, not a weak control: the shuffle moves about two thirds of the positives. Constant weeks hold no positives. The control and its infeasibility rule are unchanged.

#### Recommendation on secondary protections

**Adopt Policy B+, only as an exploratory screen.** The declared rule does not settle it: the harm condition is met by a wide margin and the cost condition is missed by 0.2 points in one of 15 exact cells. This is therefore a judgment.

- **Gain:** the worst chance of advancing a package whose cumulative deterioration is beyond the limits falls from about 1 in 4 to about 1 in 50 (exact replay).
- **Cost:** when nothing is harmed, 5.2 points of clean-survivor probability at worst in the exact cells and at most 3.7 in the other 14. The approximation grid shows up to 12 points where only step B improves. B and C packages lose the most eligibility (up to 9 and 7 points at 50%, 2× δ).
- **Why not B:** its main cost is exactly the failure the cumulative check removes, and a survivor feeds Phase C.

Choose B instead if preserving an arm B or C survivor matters more than excluding cumulative harm before reading the secondary results by hand. Neither B nor B+ makes the look well powered: at 100% variability, no survivor remains the most likely result (64% under B+ at 2× δ), and neither establishes non-inferiority. The owner adopted B+ on 2026-12-16 (adoption record above).

#### What the simulation cannot establish

- How variable the real paired differences are. The proxies compare very different models; the 50% rows are an assumption, not a measurement.
- The correlation between steps, controls and their comparators. The independent and common-sign settings are assumed.
- Cross-metric dependence: the margin proxy (V5 against P3) and the score proxies (V5 against R0) use different comparators.
- Early-season noise. Pooled centring leaves early games a nonzero proxy mean, so the random signs give early margin a standard deviation of 0.232 against the fixed block SE of 0.188. Early non-inferiority may be harsher here than in a real look. The approximation and exact layers differ by up to 10.2 points for this and related reasons; read the exact layer where both exist.
- Real effect sizes, and the protocol's V5 adoption gates on controls (Amendment 16), which are not simulated.

## Results

Look 9 was scored on 2026-12-17 (below). The preflight sections after it record what was done before declaration and involved no candidate fitted to a real outcome.

### F1 scoring results (look 9, 2026-12-17)

**Disposition recommended: no survivor. Operational V5 stays; nothing is promoted.** Step B is Retain, but its package fails the cumulative total check, so no arm is eligible. All figures are exploratory (ledger look 9) and, like every 2022–2025 comparison here, were already examined in earlier looks, so they are not independent confirmation.

| Item | Value |
|---|---|
| Run | `ratings-lab/v1/runs/f1-solver-853eb52a94e6` (scoring commit `853eb52a94e6`) |
| Ledger | Look 9, family `v6_f1_solver`; looks 1–8 untouched; exactly one new entry |
| Outputs | SHA-256: `games.parquet` `951acd0c8f9373398d56ada6715f623b37ffd8780d67ba592a64a176be58fae9`; `predictions.parquet` `127651b5873ffe74d76d2e226cc640c341b96df23f534aa1b087a8dfa59e12e5`; `ratings.parquet` `ccd1d74571cff4fb63955ec6c34b95806d881b0ded42387a7f402c34b6b8408a`; `rating_targets.parquet` `64cfff93ebe38cb2febbd201a3a3e65aacf1b1bf74c9ba5f649db12a1f10a813`; `metrics.json` `4e2796447bdc82d544e47e76ca87e3cbb72fc5cc4ba7726f1b26eb57810123a4`; `scoring.json` `2c970746d6baedb849be6a83ecad5546183077965103ddbe5378d48fd313b091` |
| Reproduction | `report` from the same commit returned identical results and registered no look |
| Population | FBS-vs-FBS regular season, 2022–2025, 2,998 games, 62 season-week blocks; early window weeks 0–4 (815 games) |
| Integrity | No pause; every control outcome, step and decision quantity finite |

#### Decision

| Arm | Outcome | Why |
|---|---|---|
| A (vs V5-RS) | **Early specialist** | Overall gain 0.414 clears δ, Holm p 0.003, beats P-A. Not Retain: its total gain is −0.209, below the −0.10 limit. Early gain 1.036 (Holm p 0.003, lower bound 0.613) and overall lower bound 0.189 qualify it as a specialist. A specialist is never a survivor |
| B (vs A) | **Retain** | Gain 0.155 ≥ 0.10, Holm p 0.036, lower bound 0.032 > 0, beats P-B, early gain 0.298 ≥ 0.15 (Holm p 0.046), team score +0.053, total +0.035, every season positive |
| C (vs B) | **Close** | Upper bound 0.011 is below δ = 0.05 |
| Eligible | None | B's cumulative margin (+0.569, lower 0.331) and early lower bound (0.920) pass, and so does cumulative team score (+0.121), but cumulative total is **−0.174, below the −0.10 limit** |
| Survivor | **None** | |

By my reading of these receipts (not a runner output), step B would also have been eligible under Policy A or B, which have no cumulative secondary check: its step bounds on team score and total pass. The cumulative total check is what Policy B+ added, and it is the whole reason there is no survivor.

#### Step comparisons (margin MAE gain; positive is better; 95% season-week block bootstrap)

| Step | Comparator | Overall gain [95% block CI] | Holm p | Early gain [95%] | Early Holm p | Over control [95%] | Team-score gain [95%] | Total gain [95%] | Margin gain by season 2022/23/24/25 | Outcome |
|---|---|---|---|---|---|---|---|---|---|---|
| A | V5-RS | 0.414 [0.189, 0.652] | 0.003 | 1.036 [0.613, 1.498] | 0.003 | 0.514 [0.328, 0.702] | 0.068 [−0.010, 0.152] | −0.209 [−0.266, −0.153] | 0.356 / 0.763 / 0.247 / 0.292 | early_specialist |
| B | A | 0.155 [0.032, 0.282] | 0.036 | 0.298 [0.015, 0.570] | 0.046 | 1.787 [1.247, 2.412] | 0.053 [0.007, 0.099] | 0.035 [0.024, 0.047] | 0.349 / 0.151 / 0.091 / 0.036 | retain |
| C | B | −0.004 [−0.019, 0.011] | 1.000 | −0.043 [−0.071, −0.016] | 1.000 | −0.004 [−0.037, 0.026] | −0.001 [−0.008, 0.006] | 0.004 [−0.009, 0.017] | 0.011 / −0.002 / −0.018 / −0.007 | close |

Gains are in points of margin MAE; team-score and total columns are gains over the step's comparator.

#### Cumulative comparison with Operational V5

| Arm | Margin gain [95%] | Early gain [95%] | Team-score gain [95%] | Total gain [95%] |
|---|---|---|---|---|
| A | 0.414 [0.189, 0.652] | 1.036 [0.613, 1.498] | 0.068 [−0.010, 0.152] | −0.209 [−0.266, −0.153] |
| B | 0.569 [0.331, 0.806] | 1.334 [0.920, 1.793] | 0.121 [0.039, 0.208] | −0.174 [−0.230, −0.119] |
| C | 0.565 [0.327, 0.802] | 1.291 [0.882, 1.745] | 0.120 [0.041, 0.207] | −0.170 [−0.224, −0.117] |

Every arm improves margin and early margin and is flat or better on team score, but all three are worse on total (about 0.17 to 0.21 points of total MAE). The total bound sits entirely below zero.

#### Negative controls

| Control | Gain over its real arm's comparator [95%] | Holm p |
|---|---|---|
| P-A | −0.099 [−0.411, 0.236] | 1.000 |
| P-B | −1.632 [−2.228, −1.106] | 1.000 |
| P-C | 0.000 [−0.028, 0.027] | 1.000 |

No control beat its comparator, so there is **no integrity pause** and no control clears the V5 adoption gates (`amendment_16_blocks_adoption` is false). P-A and P-B are clearly worse than the real arms; P-C is indistinguishable from F1-B in margin MAE (12.776 against 12.776).

#### Error by model (FBS-vs-FBS MAE; points)

| Model | Margin | Team score | Total |
|---|---|---|---|
| Operational V5 (= V5-RS) | 13.345 | 9.585 | 13.490 |
| R0 | 13.519 | 9.458 | 12.839 |
| F1-A | 12.931 | 9.517 | 13.699 |
| F1-B | 12.776 | 9.464 | 13.664 |
| F1-C | 12.780 | 9.465 | 13.660 |
| B1 (A + learned ρ) | 12.832 | 9.466 | 13.684 |
| B2 (B1 + tier means) | 12.788 | 9.447 | 13.673 |
| ISE (independent shrinkage) | 13.053 | 9.483 | 13.477 |
| V5-RS states, C bridge | 13.209 | 9.559 | 13.457 |
| V5 priors only | 14.072 | 9.950 | 13.668 |
| F1-B tiered priors only | 13.810 | 9.849 | 13.648 |
| P-A | 13.444 | 9.747 | 13.756 |
| P-B | 14.563 | 10.156 | 13.662 |
| P-C | 12.776 | 9.462 | 13.662 |
| Frozen P3 | 12.938 | | |

Frozen P3 margin MAE is 12.938. Head to head, F1-B beats P3 by 0.162 [−0.019, 0.350] (one-sided p 0.039), F1-A by 0.007 [−0.224, 0.224], and V5-RS is worse by 0.407 [−0.570, −0.252]. Against R0, F1-B is level on team score (−0.007 [−0.148, 0.155]) and worse on total (−0.825 [−1.019, −0.623]).

#### Margin by season

| Season | V5-RS | F1-A | F1-B | F1-C |
|---|---|---|---|---|
| 2022 | 13.606 | 13.250 | 12.901 | 12.889 |
| 2023 | 13.418 | 12.656 | 12.505 | 12.507 |
| 2024 | 13.462 | 13.215 | 13.124 | 13.143 |
| 2025 | 12.906 | 12.614 | 12.578 | 12.585 |

#### Margin by prior FBS games and calendar week

| Prior FBS games | Games | V5-RS | F1-A | F1-B | F1-C |
|---|---|---|---|---|---|
| 0 | 326 | 15.054 | 13.592 | 13.458 | 13.507 |
| 1 | 280 | 14.886 | 14.182 | 13.754 | 13.802 |
| 2-3 | 529 | 12.803 | 12.248 | 12.022 | 12.019 |
| 4-5 | 527 | 13.489 | 12.970 | 12.641 | 12.615 |
| 6-7 | 528 | 12.550 | 12.873 | 12.802 | 12.792 |
| 8+ | 808 | 12.902 | 12.689 | 12.726 | 12.730 |

| Calendar week | Games | V5-RS | F1-A | F1-B | F1-C |
|---|---|---|---|---|---|
| 0-1 | 192 | 15.195 | 14.498 | 13.871 | 13.939 |
| 2 | 193 | 14.123 | 12.129 | 12.221 | 12.258 |
| 3 | 203 | 15.691 | 15.000 | 14.611 | 14.655 |
| 4 | 227 | 13.332 | 12.517 | 12.247 | 12.271 |
| 5-8 | 859 | 13.080 | 12.611 | 12.409 | 12.380 |
| 9+ | 1324 | 12.778 | 12.782 | 12.745 | 12.747 |

Gains concentrate in weeks 0–8 (week 2 alone: 14.123 to 12.221). From six prior games on, F1-B is no better than V5-RS (12.802 against 12.550 at 6–7 games) and slightly better at 8+.

#### Attribution (FBS-vs-FBS margin, gain [95%])

| Component | Gain |
|---|---|
| Estimator, A − V5-RS (same RS bridge) | 0.414 [0.189, 0.652], Holm p 0.003 |
| Estimator, B − A (same RS bridge) | 0.155 [0.032, 0.282], Holm p 0.036 |
| Bridge, C − B (same states) | −0.004 [−0.019, 0.011], Holm p 1.000 |
| Descriptive: V5-RS states with the C bridge − V5-RS | 0.136 [0.041, 0.229] |

The C bridge helps V5's own states by 0.136 but adds nothing to F1-B's.

#### F1-B decompositions and independent shrinkage

| Decomposition (FBS-vs-FBS margin gain [95%]) | Value |
|---|---|
| Independent shrinkage over V5-RS (ISE − V5-RS) | 0.292 [0.056, 0.531] |
| Joint adjustment (A − ISE) | 0.122 [0.065, 0.186] |
| Learned carryover ρ (B1 − A) | 0.099 [−0.007, 0.200] |
| Tier means (B2 − B1) | 0.043 [−0.095, 0.188] |
| FCS composite (B − B2) | 0.013 [−0.033, 0.056] |

Independent shrinkage (the same prior-anchored shrinkage without the joint opponent adjustment) accounts for 0.292, and the joint adjustment adds 0.122. Within F1-B, only the carryover is close to a gain; tier means and the FCS composite are indistinguishable from zero on FBS-vs-FBS margin. On FBS-vs-FCS games (485), tier means improve margin by 1.130 [0.776, 1.493], and the FCS composite adds 0.692 [−0.153, 1.570]. The joint adjustment costs 0.035 of team-score MAE on FBS-vs-FBS [−0.070, 0.001] and is worse on FBS-vs-FCS margin (−0.265).

#### Updates against priors-only arms (margin gain, by prior FBS games)

| Prior games | F1-A over its priors-only arm | F1-B | F1-C |
|---|---|---|---|
| 0 | 0.27 [0.05, 0.53] | 0.28 [0.10, 0.51] | 0.24 [0.06, 0.47] |
| 1 | 0.80 [0.31, 1.35] | 0.47 [0.15, 0.93] | 0.42 [0.11, 0.88] |
| 2-3 | 0.89 [0.49, 1.35] | 0.77 [0.44, 1.06] | 0.78 [0.45, 1.05] |
| 4-5 | 0.65 [0.20, 1.08] | 0.83 [0.53, 1.13] | 0.85 [0.55, 1.15] |
| 6-7 | 1.58 [1.02, 2.12] | 1.37 [0.91, 1.79] | 1.38 [0.94, 1.78] |
| 8+ | 1.81 [1.36, 2.24] | 1.62 [1.18, 2.01] | 1.61 [1.19, 2.00] |

Evidence helps from the first game on. Priors-only F1-B (13.810) is better than priors-only V5 (14.072), so the tiered priors help before any update. F1-B's gain from updating is smaller than F1-A's at one prior game (0.47 against 0.80) and larger at 4–5 (0.83 against 0.65).

#### Selected hyperparameters

| Arm | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|
| F1-A | `k` 64/64, γ 1.00 | same | same | same |
| F1-B (and C) | `k` 32/32, γ 1.00 | same | same | same |
| P-A | `k` 128/128, γ 1.00 | same | same | `k_off` 64, `k_def` 128, γ 1.00 |
| P-B | `k` 8/8, γ 1.00 | same | same | same |

Every selection uses γ = 1.00 (no age decay). P-A sits on the upper edge of the `k` grid and P-B on the lower edge. Reported ratings before 2022 use the 2022 selection. The residual variance σ̂² is 10.0–11.5 for F1-A and 9.7–11.2 for F1-B across seasons, never floored; τ / (s√v0) is 0.41–0.47 (offense) and 0.33–0.38 (defense) for F1-A in 2016–2025, and 0.61 / 0.48 for F1-B in 2022 and 2025.

#### Rating stability and uncertainty

- **Convergence:** the share of team ratings within 1.645 posterior standard deviations of their end-of-season value is 94–97% at week 1 and at least 98.9% from week 7, for offense and defense, in both arms.
- **Week-to-week change:** the mean change in the rating `R` falls from 0.115–0.130 at week 2 to about 0.05 by week 10 and 0.008–0.010 at week 16 (rank churn 7.4 places at week 2, 0.5–0.9 at week 16). F1-B churns less than F1-A at most weeks (for example 2.5 against 2.9 places at week 12).
- **Prior-weight proxy** (diagnostic only; the joint solve couples parameters): offense 1.00 at week 1, 0.75 (A) and 0.72 (B) at week 4, 0.58 and 0.54 at week 8, 0.44 and 0.45 at week 16.
- **Model selection:** the model confidence set over V5-RS, A, B and C keeps B (p = 1.00) and C (0.58) and eliminates A (0.019) and V5-RS (0.000). The superior-predictive-ability test against V5-RS is p < 0.001 (largest standardized gain: B, t = 4.64).
- **FBS-vs-FCS** (485 games, reported separately): F1-B margin MAE 14.653 against V5-RS 16.003, while F1-A (16.513) is worse than V5-RS.

#### Numerical warnings and integrity

- The scoring run and the report run each emitted the same Apple Accelerate matmul flags (2,795 of each of divide-by-zero, invalid value and overflow), identical between the two runs. These match the flags that the [numerics check](#amended-preflight-results-2026-12-16-non-scoring) found spurious (finite operands and results, products within the error bound). Nothing was suppressed. Every decision quantity was finite, and no stop gate fired.
- No 2026 data, Production, Neon, R2 or deployment surface was touched. Nothing is pushed.

#### Reading

- **What F1-B delivers:** a margin gain over V5 of 0.57 points (lower bound 0.33) that is positive in all four seasons, concentrated in weeks 0–4 (1.33 early) and in teams with at most five prior games. It is also the best margin model here, ahead of frozen P3.
- **What blocks it:** all three arms degrade total MAE against V5 by 0.17 to 0.21 points, outside the −0.10 limit, with an upper bound still below zero. The independent-shrinkage arm alone has a total MAE (13.477) at V5's level, so the degradation arises in the joint adjustment, though total was not decomposed formally.
- **What it does not show:** no non-inferiority on team score or total was established, the later-season (6+ games) margin gain is absent, and the bridge and FCS composite add nothing measurable on FBS-vs-FBS.

**Recommended disposition (owner decision).**

1. Record F1 at look 9 as **no survivor**; keep Operational V5 as the incumbent and promote no F1 candidate. Do not pass an F1 estimator to Phase C as a survivor input.
2. Record F1-A as an early specialist and F1-B as a Retain step whose package fails cumulative total. Neither gives a deployable rating for total.
3. Treat any use of F1-B for margin or early-season weeks only as a **new proposal**: it needs its own contract, declaration and look. This look supplies no basis for retuning here, and the total deterioration must be addressed first (the F3 possession team-score work owns the total target).
4. Do not start Phase C implementation on F1 outputs. No further F1 look is requested.

### Amended preflight results (2026-12-16, non-scoring)

**Status: all §12 stop gates passed under Amendment 2.** No candidate was fitted to a real outcome.

| Item | Value |
|---|---|
| Commit | `ea39624e8adf` (code `1cf9845e`) |
| Preflight stage | `ratings-lab/v1/runs/f1-solver-preflight-ea39624e8adf/preflight.json` |
| Stage SHA-256 | `de18d04b5a18c3e41b9476d319b6557d23c4dbe941063f8dea7db40591652f16` |
| Rerun | All 11 deterministic receipts byte-identical |

**Gates.** Parity, lineage, the postseason audit, the priors-only identities and the synthetic sign checks are byte-identical to stage `f1-solver-preflight-1296008ac2bc`. Unpermuted control units are unchanged: P-A 31 of 16,374, P-B 0 of 1,310, P-C 9 of 8,520. Assignments changed: 16,123, 1,168 and 1,484; P-C has 2,059 games in constant-indicator weeks. `numerics.json` reports no failures and no unchecked warning sites (forecast error bound 4.4e-13 points; the smallest synthetic-look threshold margin is 1.9e-3).

**What changed against `1296008ac2bc`:**

| Receipt | Change |
|---|---|
| `input_hashes.json` | Module hashes; the analysis script is now pinned |
| `structure.json` | Tier season pairs drop by one from 2017 (none through 2017, one in 2018); control `changed` counts added |
| `synthetic_run.json` | F1-B-based selections and synthetic MAE move with the priors; the look still ends `paused` on P-A |
| `warmup.json` | The F1-B probe states use the new priors, so their with/without-warm-up figures move |
| `power.json` | The two secondary checks are now point estimates |
| `numerics.json` | New |

**Joint power (§7.5), per step.** Joint Retain pass probability at the strict first Holm step, team-score true gain 0 / half the margin gain:

| Step (δ) | True gain δ | 1.5δ | 2δ |
|---|---|---|---|
| A (0.15) | 14.2% / 18.2% | 34.0% / 42.2% | 52.0% / 62.8% |
| B (0.10) | 5.0% / 6.6% | 14.2% / 18.2% | 26.6% / 33.8% |
| C (0.05) | 1.2% / 1.5% | 2.7% / 3.5% | 5.0% / 6.6% |

These are higher than before (step A at δ was 0.6% / 1.9%) because the secondary bounds no longer decide. The look is still weakly powered. These figures cover step Retain only, not cumulative eligibility; the [evidence](#e-policy-b-against-a-and-b) above covers that.

**Implementation readings.**

- The margin check behind `could_change_a_selection_or_decision` now also measures the distance to the four point-estimate limits, step and cumulative.
- The runner applies the cumulative limits as exactly `gain >= limit`. The Amendment 2 simulation allowed a `1e-12` tolerance, so the two can differ only within `1e-12` of a limit.
- FBS cold starts in `structure.json` still test for a previous terminal value in all seasons; only tier learning excludes 2015.
- `f1_amendment2_analysis.py` keeps its own copy of the pre-amendment rule. A dry run reproduces stage `…9c482a4f2572` except `input_hashes.json` and `numerics.json`; the latter differs in the F1 test count (107 to 131) and source line numbers, with the same executions and magnitudes. Its note that B and B+ are not implemented in the runner is historical.

### Scoring readiness (2026-12-16; executed 2026-12-17)

*Superseded by the [scoring results](#f1-scoring-results-look-9-2026-12-17): the declaration used the explicit stage below and passed without a code change.*

**Ready to declare once the owner gives approval 3.** No technical blocker is known. The ledger has 8 looks, and `conf/research/offseason_2027/f1_rating_solver.json` does not exist.

1. `declare` must name the stage, because `HEAD` has moved past the preflight commit: `--preflight-stage ratings-lab/v1/runs/f1-solver-preflight-ea39624e8adf/preflight.json`.
2. Commit the written config; `score` requires a clean tree.
3. Any change to a pinned module, including the analysis script, needs a new preflight first.

The open risk is statistical, not technical: no survivor remains the most likely result, and a B+ survivor establishes no non-inferiority on team score or total.

### Preflight results (2026-12-16, non-scoring)

**Superseded by the [amended preflight](#amended-preflight-results-2026-12-16-non-scoring).** All §12 stop gates passed; the owner's review of these results led to Amendment 2. The text below is the record as reviewed.

#### Identity

| Item | Value |
|---|---|
| Commit | `1296008ac2bc` |
| Preflight stage | `ratings-lab/v1/runs/f1-solver-preflight-1296008ac2bc/preflight.json` |
| Stage SHA-256 | `d9f4bb8ec56d8908b54aedc4f142a6e9b7e3b65dda36842e039ca18a8a383d54` |
| Rerun | All 10 deterministic receipts byte-identical |
| Mirror stage | `ratings-lab/v1/runs/f1-solver-mirror-e75498442bd163ba/mirror.json`, SHA-256 `86bca1aeb4715aefa579cc00851650e4d1d0bf65e96ea9dd1ff09880591b10d3` |

The one-time read-only Preview R2 mirror (Amendment 1, item 4) fetched `ratings/observations.parquet` (285,952 rows), `priors.parquet` (4,537) and `terminal.parquet` (8,694) through the bridge manifest and the rebuild root manifest. Hashes and row counts matched, and every row is a development season.

#### Gates

| Check | Result |
|---|---|
| Frozen V5 against the full-population common bridge | Maximum difference 0.0 (7,318 rows) |
| V5-RS against Operational V5, margin and total | 0.0 (6,025 games) |
| Composed regular-season bridge against `replay_frozen_p3` baseline | 0.0 (7,691 games) |
| Priors-only limit and z ↔ PPP round trip, A and B/C | 0.0 |
| Synthetic sign checks | Passed; venue loads on `h` only |
| Defense-row mirror check | Passed; 16,374 usable regular-season possession sets |
| Unpermuted control observations (limit 5%) | P-A 31 of 16,374 (0.19%); P-B 0 of 1,310; P-C 9 of 8,520 (0.11%) |
| Full 75-configuration look on synthetic targets | 32 s (budget 2 h) |

The synthetic look ends with all three steps `paused`, because P-A beats V5-RS. Synthetic outcomes are unrelated to the real games behind the V5-RS states, so this exercises the pause path and says nothing about the real controls.

**Postseason audit (§2.4): passed.** None of 34,080 regular-season V5 states used same-season postseason evidence, and every postseason kickoff follows that season's last regular game. All 1,547 team-units with postseason games have terminal values that include them. That is previous-season information, which §2.4 permits. All 3,910 priors with a previous terminal value equal its carryover.

#### Joint power (§7.5): near zero

Joint Retain pass probability at the strict first Holm step (p < 0.05/6):

| Step (δ) | True gain δ | 1.5δ | 2δ |
|---|---|---|---|
| A (0.15) | 0.6% / 1.9% | 2.0% / 6.2% | 3.7% / 11.5% |
| B (0.10) | 0.1% / 0.4% | 0.6% / 1.9% | 1.4% / 4.3% |
| C (0.05) | 0.0% / 0.0% | 0.1% / 0.1% | 0.1% / 0.4% |

Each cell is (team-score true gain 0) / (team-score true gain half the margin gain); total true gain is 0.

- The margin MDE is 0.23 overall and 0.53 early, so every step is exploratory.
- The non-inferiority bounds drive the result. Pooled team score (> −0.05) has a proxy standard error of 0.063 and passes 12% of the time at zero team gain. Pooled total (> −0.10, standard error 0.087) passes 20% of the time.
- The proxies (V5 against P3 and R0, all already examined) compare very different models. An F1 arm and its comparator are likely more correlated, so these figures are probably pessimistic. The preflight cannot measure how much.
- Thresholds change only by a dated amendment made before the declaration.

#### 2015 warm-up investigation

2015 standardizes with (c, s) = (0, 1), so its terminal "z" is raw points per possession. Targets here are synthetic; V5-RS features are the real benchmark states.

**Initialization and transition.** First-cutoff 2015 states equal the prior z (all 0). From the next week, with evidence, mean offense and defense z move to about +2.0 and −2.0, the raw-PPP level.

**Scale.** V5-RS mean offense/defense z is about 1.62/−1.42 in 2015, 0.74/−0.01 in 2016 and 0.4/0.5 from 2017, so V5 itself carries the artifact. 2016 priors inherit it (mean FBS prior z +1.26/−1.21).

**F1-B tier learning** (input-only). This channel was not anticipated in the design. Learned values for 2022, with 2015 → without 2015:

| Unit and tier | Carryover ρ | Prior variance v0 |
|---|---|---|
| Offense P4 | 0.22 → 0.62 | 0.47 → 0.33 |
| Offense G5 | 0.23 → 0.49 | 0.45 → 0.33 |
| Defense P4 | 0.06 → 0.61 | 0.42 → 0.18 |
| Defense G5 | 0.01 → 0.57 | 0.42 → 0.20 |

For 2025, ρ is still 0.08–0.30 with 2015 against 0.43–0.55 without. Tier means and the FCS composite variance are shifted the same way. As written, step B would mostly test priors with very little carryover, for a reason unrelated to football.

**Bridge.** Keeping 2015 raises the pooled feature SD from about 0.4–0.6 to about 0.8–0.9. Mean absolute change in 2022–2025 forecasts when rows are dropped from training, on synthetic outcomes (points; a forecast change, not an MAE change):

| States | Margin, without 2015 | Total, without 2015 | Margin, without 2015–2016 |
|---|---|---|---|
| V5-RS | 0.44 | 0.39 | 0.55 |
| F1-A, across probe configurations | 0.10–0.38 | 0.31–1.56 | 0.29–0.57 |
| F1-B, across probe configurations | 0.21–0.38 | 0.15–1.14 | 0.37–0.64 |

The shift differs by configuration, so tuning could partly respond to the artifact.

**Recommendation (nothing changed).**

1. Before declaration, consider a dated amendment that excludes 2015 from F1-B tier learning. Consequence: 2018 would then have one season pair and fall back to V5 priors, which changes §3.7's "2015–2017" fallback to 2015–2018. The remaining 2016→2017 pair still carries part of the inflation through 2016.
2. Leave 2015 in bridge training for every arm and disclose the sensitivity. Dropping it would also have to apply to V5-RS, which would end its parity with Operational V5 and change the step A comparator.

#### Other findings to disclose

- **The bridge has no venue signal.** `home_host` is 1 and `venue_unknown` is true for every game in the pinned frame, so both are dropped. Neutral-site games get the same intercept as home games. This is true of V5 too.
- **V5 neutral priors by team-unit.** 11 team-units have no certified prior row and use V5's (0, 1), which is what V5's own states used: Incarnate Word offense and Southern Utah defense (2015); North Dakota both and The Citadel defense (2021); Lamar defense and Tarleton State both (2022); Bryant and McNeese defense (2023); South Dakota State defense (2024).
- **FBS cold starts:** Coastal Carolina and UAB (2017), James Madison (2022), Delaware (2025).

#### Implementation readings for owner review

These are literal or mechanical readings. None changes an arm, threshold, grid or population.

- **P-B** shuffles the P4/G5 labels, then deals each real tier's priors among the teams now carrying that label. This keeps each tier's set of priors exactly, as §6's "stays the same" column requires. Shuffling `z_term` within each permuted tier, read literally, would not.
- **Control seed** `step` is the decision step (P-A 1, P-B 2, P-C 3); P-B uses week 0. Only P-A redraws.
- **ρ and v0** are fitted per tier and unit. B1 and B2 keep V5 priors for FCS teams.
- **Frozen V5 parity** uses the persisted certified V5 corpus `fb0baf90841f51d42958665c`, pinned in the runner.
- **Reported ratings** for seasons before 2022 use the configuration selected for 2022.
- **Protocol adoption flag** on controls reuses the F3 runner's V5 gates, so that module is in the pinned hash list.
- **Power simulation** takes each step's control head-to-head to pass when the overall test does.
- **Declaration config** is written by `declare`, as in F3, so it is not in the repository yet.
