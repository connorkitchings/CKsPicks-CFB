# E2 matchup-interaction planning review (revision 3)

- **Status:** Revision 3. Research direction approved 2026-12-19 (A1–A6); feasibility contract drafting authorized; no execution.
- **Governs:** [Amendment 2](../2026-12-14/v6-research-completion.md#amendment-2) (draft). Background: [matchups and game environment](../../planning/v6-matchup-and-game-environment.md).
- **Authorizes:** documentation only. It does not authorize a real candidate fit, a declaration, ledger look 13, Phase F, 2026 data, Production changes or a push. Amendment 16 is unchanged and binding. All frozen results and dispositions are preserved. The 2026 holdout stays sealed.
- **Successor:** the non-scoring [E2 feasibility contract](e2-feasibility-contract.md) (draft, owner review pending).

This review is self-contained: it restates every definition it uses.

## 1. Status ladder and Amendment 16

**Ladder** (each rung is a separate decision):

1. Statistical eligibility.
2. Incremental predictive contribution.
3. Research finalist selection.
4. Independent confirmation eligibility (a separate Phase F contract only).
5. Production adoption (a promotion contract that resolves Amendment 16).

**Position today.** No candidate, including the frozen Phase D blend and Phase E finalist B, has **authorized** Phase F eligibility. The look 12 phrase "no holdout eligibility" means exactly this; see the dated clarification in the [Phase E contract](../2026-12-18/phase-e-predictive-distributions.md).

**Amendment 16 analysis** is kept in four parts, and E2 records but does not decide any of them:

- *Explicitly established by text.*
- *Follows from recorded results.*
- *Inference.*
- *Governance decisions.*

**No-qualifier rule.** If nothing qualifies, V5 is retained, the record states that no confirmation evaluation occurred, 2026 stays sealed with its exposure exclusions intact (it is not declared spent), and P3's 2027 forward test is kept.

## 2. Sign convention

Every comparison reports **gain = reference loss − challenger loss**, where loss is the absolute team-score error, as a whole-block, game-weighted mean. Positive values favor the challenger. Intervals, p-values and rules all use this one convention.

## 3. Arms

All arms use the 2,998 FBS-vs-FBS games of 2022–2025 (5,996 team rows; one row per team-game).

**Notation.**

- `r` = actual team points − blend expected team points.
- `z(·)` = input standardized with the training fold's mean and SD.
- Offense `O` is the row's team; defense `D` is its true opponent.
- Profiles are taken at the row's weekly cutoff.

| Arm | Prediction | Fitted to | Inputs |
|---|---|---|---|
| `blend` | Frozen Phase D expected team points | None (frozen) | — |
| `add` | `blend + β·z(M)` | `r` on training rows | Main effects `M` |
| `int` | `blend + β·z(M) + γ·I` | `r` on training rows, separate fit | `M` plus `I = (I1, I2, I3)` |
| `int_plc_m`, m = 1..20 | `blend + β·z(M) + γ·I^(m)` | `r`, independent fit, with training interactions deranged by the same rule | `M` from the true opponent; `I^(m)` from donor defenses |
| `add_plc_m`, m = 1..20 | `blend + β·z(M^(m))` | `r`, independent fit, with training inputs deranged by the same rule | `M^(m)`: offense profile from donor offenses, defense profile from donor defenses |

**Main effects `M`:**

- `PROE_O`: offensive neutral pass rate over expected.
- `C_O = SR_pass,O − SR_rush,O`: offensive pass-minus-rush success-rate contrast, opponent-adjusted.
- `X20_O`: offensive 20+ yard play frequency, opponent-adjusted.
- `V_D = SR_pass,allowed,D − SR_rush,allowed,D`: defensive pass-minus-rush vulnerability, opponent-adjusted. Higher means more vulnerable to the pass relative to the run.
- `X20_D`: defensive 20+ yard frequency allowed, opponent-adjusted.

**Interactions**, formed from training-fold-standardized inputs and not re-centred:

- `I1 = z(PROE_O) · z(V_D)`
- `I2 = z(C_O) · z(V_D)`
- `I3 = z(X20_O) · z(X20_D)`

Every main effect that appears in an interaction stays in both `add` and `int`. FBS-vs-FCS rows get no layer (FCS profiles are not built); they are reported separately as `blend`, with coverage counts only.

**Reference comparisons:**

| Comparison | Reference | Challenger | Role |
|---|---|---|---|
| H_int | `add` | `int` | Incremental interaction |
| Interaction placebo | Mean over m of `\|e_int_plc_m\|` | `\|e_int\|` | Pairing control |
| H_add | `blend` | `add` | Additive increment |
| Additive placebo | Mean over m of `\|e_add_plc_m\|` | `\|e_add\|` | Additive control |
| `U` | `blend` | `int` | Useful forecasting improvement |
| Amendment 16 record | V5 | each `int_plc_m`, each `add_plc_m`, and each aggregate | Adoption restriction (reported) |

## 4. Ridge specification (fixed; no data-driven tuning)

**Objective:** minimize `Σ_i (r_i − x_i β − w_i γ)² + σ̂² (‖β‖²/τ_M² + ‖γ‖²/τ_I²)`.

This is an **unnormalized** sum of squares, the MAP estimate under priors `β ~ N(0, τ_M²)` and `γ ~ N(0, τ_I²)`. `w` is absent in `add` and `add_plc`.

- **`σ̂²`:** sample variance (n − 1) of `r` on the fold's training rows, fixed before the layer is fitted.
- **Intercept:** none (`α ≡ 0`). Training inputs are centred, so the slopes are unaffected, and the layer cannot re-calibrate the blend's overall bias.
- **Units:** `β` is points of team score per training-fold SD; `γ` is points per unit product of z-scores.
- **Penalties:** `τ_M = 0.5` and `τ_I = 0.25`, both **provisional** until the feasibility contract is reviewed. Main-effect and interaction penalties are applied separately. Placebo fits use identical settings.
- **Rows:** home and away rows are entered as separate rows. Their dependence affects uncertainty, which the bootstrap handles, not the point fit.

## 5. Temporal schedule (2020 excluded throughout)

**Measurement construction** (point-in-time, per measurement season S):

| Measurement season | Expected-pass model trained on plays from | Preseason prior from |
|---|---|---|
| 2018 | 2015–2017 | 2017 final profile |
| 2019 | 2015–2018 | 2018 |
| 2021 | 2015–2019 | 2019 |
| 2022 | 2015–2019, 2021 | 2021 |
| 2023 | + 2022 | 2022 |
| 2024 | + 2023 | 2023 |
| 2025 | + 2024 | 2024 |

- **Weekly cutoffs** use the season's earlier-week plays only (available at kickoff + 6 h).
- **Opponent adjustment** uses V5's adjuster on that season's games before the cutoff, exactly once. The preflight verifies the adjuster's cutoff behavior.
- **League reference rates** come from prior seasons plus season-to-date plays before the cutoff.
- **Shrinkage pseudo-counts** for season S come from split-half reliability over seasons in [2015, S), excluding 2020. Inputs only, no scores.
- **Prior regression weights** use the same expanding rule.
- No later-season information ever enters an earlier measurement.

**Residual-model folds** (a separate step from measurement construction):

| Headline fold | Training residual seasons | Standardization rows | Coefficients |
|---|---|---|---|
| 2022 | 2018, 2019, 2021 | Those training rows | Fixed for the season |
| 2023 | + 2022 | 2018–2022 | Fixed for the season |
| 2024 | + 2023 | 2018–2023 | Fixed for the season |
| 2025 | + 2024 | 2018–2024 | Fixed for the season |

**Amendment 10:**

- 2022 has exactly three earlier residual seasons. That supports fitting, but no validation season with three prior seasons exists for tuning.
- Hence the fixed policy, used in every fold. No season selects or tunes, so Amendment 10 is satisfied without relaxation.
- Headline outcomes for 2022–2024 are used **only as training targets for later folds, and only inside look 13**.

## 6. Football measurements

- **Performance measures** (opponent-adjusted once): rush success rate, pass success rate and 20+ yard frequency, for offense and for defense allowed.
- **Tendency** (not adjusted by default): offensive neutral pass rate over expected. Neutral situations are downs 1–2, score within ±14 and quarters 1–3. The expected-pass model uses down, distance to go, yards to goal, score at the snap and quarter; there is no clock. The preflight reports how much the tendency depends on opponents, from inputs only. A defensive "pass rate faced" is excluded as mostly the opponent's choice.
- **Play treatments:**
  - Sacks are passes (verify `dropback = 1`).
  - Scrambles are passes if identifiable; otherwise the share is recorded as a limitation.
  - Designed quarterback runs are rushes (they cannot be separated).
  - Kneels and spikes are excluded.
  - Ambiguous plays (both or neither of `rush_attempt` and `dropback`) are excluded, with the share reported and a cap declared.
  - Garbage time is excluded via the upstream flag, verified consistent across 2015–2025.
  - Penalties, two-point tries, special teams and overtime are excluded.
- **Duplication:** contrasts and tendencies are used, not levels. Duplication is tested by H_add and the additive placebo, not assumed absent.

## 7. Placebo mechanics

- **Procedure:** a **one-to-one constrained derangement** without reuse.
  - Within each stratum, the true opponents' defensive profiles are permuted among the recipient rows. Each true profile is used exactly once, which preserves the marginal distribution.
  - Constraint: a row's donor is never its own team and never its true opponent.
  - Strata are (season, week, opponent prior-game band: 0–1, 2–3, 4–5, 6–7, 8+).
  - **Sparse fallback:** a stratum with fewer than 4 rows, or no valid derangement, merges with the adjacent band within the week, then with the adjacent week. Donor profiles are always evaluated **at the recipient's cutoff**, so availability is identical.
  - Training seasons use the same rule.
- **Kept exactly:** the blend forecasts, every main effect (from the true opponent), the offense profile, rows and folds. Tests verify bitwise equality.
- **Determinism:** derangement m is seeded by SHA-256(`20260928`, m, season, week, band). Rejection sampling has a fixed retry cap, with a deterministic cycle-swap repair; any unrepairable stratum is recorded.
- **Matching quality reported:** share of rows matched exactly on band, mean absolute difference in games played between donor and true opponent, and the correlation between donor and true profiles for each m.
- **`add_plc`:** the same machinery, deranging offensive profiles among the stratum's offenses (never self) and defensive profiles among defenses (never self, never true opponent). 20 independent fits, aggregated as the mean absolute error over m.
- **Amendment 16 reporting:**
  - The number of the 20 `int_plc` and 20 `add_plc` fits that individually clear the V5 gates.
  - Separately, the V5 gates applied to the aggregate control, with per-row losses averaged over m for team score, margin and total.
- **Unresolved governance (Phase F, not E2):**
  - Which control is "the family's negative control" for adoption: `int_plc` or `add_plc`, individual fits or the aggregate.
  - What count or aggregate rule constitutes "clears".
  - Whether an adoption restriction bars confirmation.
- E2 records everything and decides none of these. No placebo variant is selectable, and no look is added.

## 8. Decisions

**Statistics for every comparison:**

- Two-sided 95% intervals from 2,000 season-week block resamples, seed `20260928`, one shared index matrix.
- The Phase E p-value: null-centred, one-sided in the claimed direction with the add-one correction, doubled.
- Game-level and dyadic team-clustered intervals are reported, not decisive.

**Holm:** over the fixed family {H_int, H_add}, α 0.05; both hypotheses are always in the family.

**Magnitude classes** (for gain interval [L, R], mean g, provisional δ = 0.03):

| Class | Condition |
|---|---|
| Point estimate meets δ (descriptive only, never establishes) | g ≥ δ |
| Improvement above zero established | L > 0 |
| Improvement above δ established (**Above**) | L > δ |
| δ ruled out (**Below**) | R < δ |
| Unresolved magnitude | L ≤ δ ≤ R |

Above, Below and Unresolved partition every interval.

**Support:**

- `S_int` = (L > 0 for `int` vs `add`) ∧ Holm pass ∧ (L > 0 for the interaction placebo) ∧ stability against `add`. Stability: no season worse by more than 0.10, and pooled weeks ≤ 4 not worse, on team score, margin and total.
- `S_add` is the same against `blend`, with the additive placebo and stability against `blend`.
- `U` = (L > 0 for `int` vs `blend`) ∧ stability against `blend`.

**Unavailable statistics:** if a statistic cannot be computed, its condition is false. Its p-value enters Holm as 1, the family stays fixed, and the reason is labelled "unavailable".

**Integrity dependency map** (applied first):

| Failure | Effect |
|---|---|
| Blend rows, 2022–2025 outcomes, earlier blend residuals, measurement inputs, expected-pass models, adjuster, fold verification, leakage test, index matrix, or reproduction | **Invalid evaluation.** No scientific conclusion, no disposition, evidence kept |
| `add` | H_add unavailable. H_int unavailable (its reference). `U` and the placebo still computed, but `S_int` is false |
| `int` | H_int, interaction placebo and `U` unavailable. H_add evaluated |
| Any `int_plc_m` | Interaction placebo unavailable, so `S_int` is false |
| Any `add_plc_m` | Additive placebo unavailable, so `S_add` is false |
| V5 files | Amendment 16 record and V5 gates unavailable. Dispositions unaffected; recorded |

**Interaction disposition** (after integrity; exhaustive over `S_int` × magnitude class × `U`):

| `S_int` | Class | `U` | Disposition |
|---|---|---|---|
| ✓ | Above | ✓ | Interaction supported above δ and useful over the blend (research-only) |
| ✓ | Above | ✗ | Incremental interaction evidence above δ. **Not** a forecasting improvement over the blend |
| ✓ | Unresolved | ✓ | Interaction supported above zero, magnitude unresolved; improves the blend |
| ✓ | Unresolved | ✗ | Interaction supported above zero, magnitude unresolved; does not improve the blend |
| ✓ | Below | any | Interaction detected but below δ: practically negligible |
| ✗ | Below | any | Close: a practically meaningful interaction is ruled out this cycle |
| ✗ | Above or Unresolved | any | Inconclusive: defer. The failed condition is named (Holm, placebo, stability, unavailable) |

**Additive label** (same grid, against `blend`): supported above δ; supported, unresolved; supported, below δ; ruled out; inconclusive. If the additive label is "supported" and `S_int` is false, the record says **additive-only improvement; no interaction claim**.

`g ≥ δ` is always reported but never establishes that an effect exceeds δ. No row reruns a test, changes a threshold or confers eligibility.

**Also reported:**

- SPA (benchmark `blend`; models `add`, `int`).
- MCS at α 0.10 over {V5, `blend`, `add`, `int`}.
- Results by season and for weeks ≤ 4.
- Coverage of the FBS-vs-FCS games.
- Exposure and exploratory statements.
- Ledger fields (run ID, commit, protocol hash, family `v6_e2_matchup_interaction`, arm, look count).
- The power disclosure declared before the run.

## 9. Power (advisory)

- The `f(0)·E[d²]` approximation, its six assumptions, and the effective-sample-size reasoning are kept from revision 2. The n_eff ranges are **planning assumptions, not bounds**.
- δ = 0.03 is provisional and needs an independent justification of practical value **before any real candidate fit**. A minimum detectable effect is never used as that justification.
- The synthetic study is specified in the [feasibility contract](e2-feasibility-contract.md).

## 10. Owner decisions

| Decision | State |
|---|---|
| Research direction | Approved 2026-12-19 (A1–A6) |
| Feasibility contract approval | Pending (draft linked above) |
| Look 13 | A separate decision after the feasibility results |
| Phase F | Separate governance and authorization |

## Correction (2026-12-19)

The no-intercept claim in §4 ("Training inputs are centred, so the slopes are unaffected") and the interaction definition in §3 ("not re-centred") are superseded by the centered interactions in [feasibility contract revision 2](e2-feasibility-contract.md): each interaction is `z_a·z_b − m_k`, with `m_k` the training-fold mean of the product. The contract governs wherever the two differ.
