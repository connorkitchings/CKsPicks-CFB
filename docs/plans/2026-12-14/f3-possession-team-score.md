# V6 F3: possession-based corrections to the scores-only ridge

- **Status:** Implemented. Scored 2026-12-14 (ledger look 8): F3-A retained and is the exploratory survivor; F3-B inconclusive; F3-C closed. Nothing adopted.
- **Created:** 2026-12-14
- **Planner:** Sol
- **Approval source:** owner, 2026-12-14: "I approve the F3 possession team-score experiment contract at: docs/plans/2026-12-14/f3-possession-team-score.md. This approval includes the mathematical formulation, fixed k = 4, measurement-specific usable exposure, candidate arms, coverage gates, decision thresholds, statistical controls, survivor rules and exploratory classification." The approval authorizes implementation and one scoring look conditional on every approved gate passing. Implementation clarifications are recorded in [Amendment 1](#amendment-1-2026-12-14-implementation-clarifications).
- **Parents:** [V6 research completion program](v6-research-completion.md), Phase B1; [possession team-score preflight](../2026-12-13/possession-team-score-preflight.md#results); [V6 model specification](../../planning/v6-model-specification.md).
- **Implementation log:** `session_logs/2026-12-14/06-f3-possession-implementation.md`. Planning: `session_logs/2026-12-14/05-v6-f3-experiment-planning.md`.
- **Commit policy:** separate planning commit. Implementation commits code, receipts and Results on local `dev`.

## Question and scope

Do possession-based corrections add predictive value to a scores-based additive model?

- **R0** is the frozen scores-only ridge from the [simple benchmarks](../2026-12-02/simple-benchmarks.md). It is both the scores-only benchmark and the additive reference `μ + O_A − D_B`.
- A negative result closes only this correction approach. It does not show that possession-first ratings, other scoring translations or possession-based strength estimation are ineffective. Possession-first rating construction stays an open question for Phase C.

### Possession volume

No possession-volume predictor or pace multiplier is introduced. R0 is fit on points per game, so team-specific scoring-environment effects are already inside it, and arm differences are **not claimed to be volume-free**. This experiment does not resolve standardized-volume team strength and does not authorize a later pace multiplier on R0.

## Formulation

Team `i` against opponent `j`:

```text
ŷ = R0 + Σ_m βo_m · w(n_om,i) · zo_m,i  +  Σ_m βd_m · w(n_dm,j) · zd_m,j

z     (a − c) / s
a     season-to-date opponent-adjusted value at the week cutoff
c     equal-weight mean of a over FBS teams with a value at that cutoff (per measure and unit)
s     SD of (a − c) over active training rows (per measure and unit)
w(n)  n / (n + 4) if n ≥ 2, else 0
n     prior available FBS-vs-FBS games with a usable value for that measure and unit
```

| Arm | Offense terms | Defense terms |
| --- | --- | --- |
| R0 | none | none |
| F3-A | `ppp` | `ppp` allowed |
| F3-B | A + `opportunity_creation` | A + creation allowed |
| F3-C | B + `finishing` | same as B (defensive finishing stays closed) |

- **Definitions:** those of the [repeatable-signals work](../2026-12-02/repeatable-signals-brief.md) (Increment 3), with the game-drop finishing rule; opponent adjustment once, within season; kickoff + 6 h availability.
- **k = 4 is fixed** for every arm and placebo. It is a design choice, not an optimized value: `w(2) = 1/3`, `w(4) = 1/2`, `w(8) = 2/3`. Any later tuning must use chronological expanding windows with at least three earlier seasons.
- **Exposure:** `n` is usable games, which can be below the eligible game count `N`, mainly for finishing. Both are recorded. `N` defines the reporting bands.
- **Missing or thin data:** `n < 2` or a missing value zeros only that team's term. The opponent's term can still apply. A forecast equals R0 only when every applicable term is zero. FCS teams have no terms of their own, but an FCS offense facing an FBS defense still receives that defense's correction.
- **Fit:** OLS of (actual − R0) on the terms, no intercept. For season S: FBS-vs-FBS team rows of 2018, 2019, 2021 and scored seasons before S. A rank-deficient design stops the run.
- **Target:** certified final team points. Starting field position is diagnostic only.

## Ridge component reconstruction

- The existing runner returns forecasts, not weekly coefficients. The new runner temporarily wraps `simple_benchmark_models._ridge_fit` to record each `theta`, and edits nothing.
- **Feasibility, checked 2026-12-14 in memory:** 107 weekly fits reproduced 2,542 training-window and 3,483 headline forecasts with a maximum gap of 1.4e-14.
- `theta` holds intercept, home term, offense per team and points-**allowed** per team, so `D` has the opposite sign. Raw FBS means are not zero (offense down to −0.74, defense up to +0.86), so re-centering is required.

```text
a_i = off_i + offense corrections          b_j = def_j + defense corrections (points allowed)
O_i = a_i − mean_FBS(a)     D_j = −(b_j − mean_FBS(b))     μ = b0 + mean_FBS(a) + mean_FBS(b)
R = O + D
```

- Components are produced for every FBS team at every 2022–2025 cutoff, per arm, with `n`, `N` and `μ`. They are research artifacts, not published snapshots, and carry no uncertainty.
- Checks: forecast parity (R0 ≤ 1e-9 against pinned files; each arm against `μ + h·role + O_i − D_j`), component signs, mean `O` and `D` of zero at every cutoff after weighting and missing-value handling, forecasts unchanged by re-centering, and neutral margin equal to `R_A − R_B`.

### Coefficient capture and venue semantics

- The wrapper is a context manager that restores `_ridge_fit` in `finally`. No existing benchmark file changes.
- Tests: restoration after an exception; weekly against season-end fit identification (matched to the returned `fits` rows, with equal counts); team-to-coefficient mapping; forecast parity ≤ 1e-9.
- The home row gets `+h·role` and the away row `−h·role`, so the margin adjustment is `2h` at a home site and 0 at a neutral site: `H − W = R_home − R_away + 2h·role`. Tests cover both.

## Negative controls

One placebo per step, shuffling only the newly added measurement: P-A shuffles `ppp`; P-B keeps real `ppp` and shuffles creation; P-C keeps both and shuffles finishing.

- At each (season, week), eligible donors are FBS teams with an active term, in name order.
- Offense and defense values are permuted **jointly**: teams are grouped by which units are observed, and each recipient takes one donor's (`zo`, `zd`) pair within its group. Finishing is offense only.
- Missingness and the recipient's own `w` stay in place. Coefficients are refit by the same procedure.
- Seed `default_rng([20261214, season, week, step])`, one realization per step.

## Uncertainty, p-values and decisions

- Metric: team-score MAE gain over the immediately preceding arm; 2,998 FBS-vs-FBS games, 5,996 rows, 2022–2025, fallback rows included.
- Paired season/week block bootstrap: 2,000 replicates, seed `20260928`. Intervals and p-values come from the same replicates, and one index matrix pairs every comparison: steps, placebos, head-to-head, cumulative and season slices.
- One-sided p per step: `p = (1 + #{g* ≤ 0}) / (B + 1)` with `B = 2000`. A replicate exactly at zero counts against the arm.
- Holm across the three steps, using `repeatable_signals.holm`: sorted p-values are multiplied by 3, 2, 1, made monotone and capped at 1. Placebos get the same adjustment among themselves.

Apply in this order:

| Outcome | Rule |
| --- | --- |
| **Paused (family)** | Any placebo has gain ≥ its δ, Holm p < 0.05 and block 95% lower bound > 0 |
| **Close** (supported null) | Block 95% upper bound < δ |
| **Retain** | gain ≥ δ, Holm p < 0.05, block 95% lower bound > 0, beats its placebo head to head (block 95% lower bound > 0), and no season more than 0.10 MAE worse than the preceding arm |
| **Inconclusive** | Everything else |

δ: **0.05** for A over R0, **0.02** for B over A, **0.02** for C over B.

- Retention needs Holm p < 0.05 **and** a positive unadjusted block 95% lower bound.
- **Close** is evidence that the gain is below the declared practical threshold, not that the predictive effect is zero.
- **Passing control:** if any placebo meets the pause rule, the whole family pauses and no F3 arm survives or moves to Phase C or D on this look. Step results are still recorded, and only a dated owner decision can follow.
- Each placebo is also run through the protocol's V5 adoption rule and reported. If one clears it, the family carries that flag and supports no adoption claim (protocol Amendment 16).

**Survivor.** An arm is eligible when all three hold:

1. Its own step is Retain.
2. Its cumulative gain over R0 is ≥ 0.05 with a block 95% lower bound > 0.
3. It beats every lower arm that is itself eligible (block 95% lower bound > 0).

The largest eligible arm survives. So C can advance when B is inconclusive or closed, if C is retained over B and passes 2 and 3. It then advances as a package: **no predictive value is attributed to any component whose own step was not retained.** If nothing is eligible, F3 records no survivor.

Survivor selection is exploratory. The cumulative and head-to-head comparisons are extra conditions outside the Holm family and do not establish confirmatory significance.

## Power

- Proxy: the [success-rate ridge](../2026-12-13/success-rate-ridge-comparison.md) (Increment 4) realized block SE, 0.0202, from one correction on the same ridge. It is unmeasured for these arms and may not be conservative.
- Minimum detectable gain (80% power): about 0.057 unadjusted and about 0.060 at the first Holm step. Both exceed every δ, so the look is **exploratory**.
- A true gain exactly equal to δ is retained at most about half the time, since the observed gain must reach δ. The placebo and season conditions lower power further.
- Increments of 0.02 for B and C are likely to be hard to resolve. **Inconclusive** means unresolved. Only **Close** is evidence that the gain is smaller than δ.

## Availability, activation and the coverage gate

Availability (a value exists, `n ≥ 1`, as the possession preflight measured) and active correction (`n ≥ 2`) are reported separately. This experiment's preflight reports, by season, `N` band and population:

- original availability and its parity with stage `possession-preflight-08c448d5813e`
- active-correction coverage per measure and unit
- games with both teams active, one side only, and neither
- fallback frequency (forecast equals R0)
- the differences between `N` and `n`

**Coverage gate before the look:** if active coverage for any measure and unit on FBS-vs-FBS 2022–2025 is below 70% pooled, or below 50% in any band from 2–3 up, stop and return to the owner without registering a look. These are the possession preflight's approved floors applied to activation.

## Reporting and diagnostics

- Team-score MAE and signed bias by home/away; margin and total MAE; predicted team-score and total spread against actual.
- Weeks ≤ 4; each season; bands 0–1, 2–3, 4–5, 6–7, 8+; games where both teams' `ppp` terms are active; FBS-vs-FCS.
- V5, frozen P3 (margin) and Increment 4's `r1` from saved forecasts, with no claim.
- β by fold, condition number and variance inflation; game-level and team-clustered intervals; error cancellation.
- SPA (R0 as benchmark) and MCS over R0, A, B, C and V5: reported, not deciding.
- **Offense-only and defense-only refits of F3-A** are declared now and run inside the same look. They are descriptive, outside Holm, SPA, MCS and survivor selection, and cannot be used to pick a candidate.

### Rating movement against R0

Descriptive only, in the same look. For each candidate at every 2022–2025 weekly cutoff and FBS team, and again at each season's final cutoff:

- distribution and median absolute change in `O`, `D` and `R`
- the largest absolute movements, with team, season and cutoff
- national rank changes by `O`, `D` and `R`, and the spread of each rating for the candidate and R0

These cannot affect survivor selection, add arms or justify another look.

## Implementation scope

For a later session, only after separate implementation approval.

- **Write set:** `scripts/research/f3_possession.py`, `tests/ratings_lab/test_f3_possession.py`, `conf/research/offseason_2027/f3_possession.json`, then this contract's Results, the roadmap, the exposure table and the plan index.
- **Reuse:** `repeatable_signals` (`season_team_games`, `unit_values`, `window_inputs`, `holm`), `success_rate_ridge` (loaders, `replay_r0`, `team_rows`, `_losses`, the preflight → declare → score → report pattern), `possession_preflight.byplay_refs`, `ratings_lab.scoring`, `ratings_lab.multiple_comparisons`.
- **Preflight, no candidate coefficient or forecast:** input hashes; R0 and `theta` parity; per-game and checkpoint parity with Increment 3; coverage and activation as above; power disclosure; identical rerun.
- **Tests:** `n` of 0 and 1; asymmetric histories in both home and away orientations; missing finishing only; `n < N`; later plays leave earlier inputs unchanged; earlier-season fitting; 2020 and 2026 refused; joint placebo preserves missingness and exposure; component sign, zero-mean and re-centering checks; coefficient capture and venue cases above; every decision and survivor branch; second look refused.
- **One look:** family `v6_f3_possession`, expected ledger look 8. The seven earlier looks are untouched.

## Validation and stop gates

- Focused tests, `make check`, `git diff --check`, `uv run mkdocs build --strict`.
- Any parity or hash failure means no look.
- A failed coverage gate means no look and returns to the owner.
- Changes to arms, thresholds, population or controls return to Sol planning.

## Definition of done

Preflight receipts recorded and identical on rerun; at most one registered look; every arm and placebo has a recorded outcome under the rules above; survivor or no-survivor recorded; Results, roadmap, exposure table and plan index updated; no change to Production, Neon, V5 bundles or public predictions.

## Open decisions

- **After the look.** Neither the pause nor the coverage stop occurred. What follows F3 (the F1 contract, then Phase C) needs its own owner approval.
- **Owner disposition (accepted 2026-12-14).** F3-A advances as an exploratory research candidate; F3-B is inconclusive; F3-C is closed for this formulation; V5 remains operational; possession-first rating construction stays open; no further F3 look is authorized. The next session starts F1 planning.

## Results

### Preflight (2026-12-14, non-scoring)

Run twice from clean commit `99dd7d63` with identical stage `f3-possession-preflight-99dd7d637344` (SHA-256 `9dd3b6a385f4aa92b23949df57c32c125cb6b1465c4e85b72753c06c3394aad6`), local lab storage. No correction was fit on real targets, no candidate forecast or performance was computed, and no look was registered. Before `declare`, the stage, its child receipts, the module hashes and all 35 pinned inputs were re-verified as unchanged.

**Integrity checks, all passed**

| Check | Result |
| --- | --- |
| R0 replay against pinned forecasts | 0.0 maximum difference on 3,483 headline and 2,542 training-window games |
| Coefficient capture | 162 fits captured (152 weekly, 10 season-end), original function restored, maximum R0 reconstruction gap 1.4e-14 on 12,050 team rows |
| Increment 3 parity | 28 columns on 20,148 per-game rows; `ppp`, opportunity creation and finishing on 6,160 checkpoint rows |
| Availability parity with the possession preflight | equal for opportunity creation, game-drop finishing and starting field position, both populations |
| Component identities (R0) | forecast, neutral margin, zero mean and `R = O + D` within 1.4e-14 on 8,280 team cutoffs |
| Design checks | full column rank and positive training SDs in every fold of every arm, placebo and refit; largest condition number 5.3 (F3-C) |

**Coverage gate: passed** (FBS-vs-FBS 2022–2025, 5,996 team rows; floors 70% pooled, 50% per band from 2–3 up)

| Term | Available | Active pooled | Lowest gated band |
| --- | ---: | ---: | ---: |
| `ppp` offense | 90.4% | 81.1% | 94.0% (2–3) |
| `ppp` defense | 90.4% | 81.2% | 94.2% (2–3) |
| Opportunity creation offense | 90.8% | 82.2% | 99.9% (2–3) |
| Opportunity creation defense | 90.8% | 82.2% | 100% |
| Finishing offense | 89.8% | 79.8% | 86.6% (2–3) |

No term is active at 0–1 eligible games, which is where almost every fallback sits. Across all ten seasons of FBS-vs-FBS team rows (14,752), about 15–16% of forecasts equal R0 in every arm (87% in the 0–1 band, at most 1% from 2–3 up). In FBS-vs-FCS about two thirds equal R0, and no game has a given term active on both sides. Finishing has the largest gap between eligible and usable games. The full tables by season, band and population are in `activation.json`.

**Power:** proxy block SE 0.020174 (n = 2,998) gives a minimum detectable gain of about 0.057 unadjusted and 0.060 at the first Holm step, above every δ. The look is exploratory.

### Scoring (2026-12-14, ledger look 8)

Declaration commit `4d61a107`, run `f3-possession-4d61a107d929`. `score` ran once; `report` reproduced every output byte for byte and added no ledger entry. Stored under local lab storage with SHA-256: `scoring.json` `5674472b…e33662`, `metrics.json` `4a3613be…10e998`, `team_rows.parquet` `1ecbd46c…7ab0b`, `components.parquet` `eeb981d1…a848b`, `folds.json` `1f57f7f8…0facc`, ledger entry `000008.json` `fb2eb82e…c61a16d`.

Component identities held for every arm (largest gap 1.8e-14). NumPy raised divide-by-zero, overflow and invalid-value warnings from matrix multiplication, including inside the unchanged benchmark ridge. All outputs are finite, and an element-wise recomputation without matrix multiplication reproduced the candidate and refit coefficients (6e-15), their forecasts (1.4e-14) and the headline MAEs.

**Outcome: F3-A retain, F3-B inconclusive, F3-C close. No placebo pause. Survivor: F3-A.** The advanced components are `ppp` offense and `ppp` defense. The look is exploratory, on seasons already examined by earlier looks, so this is not independent confirmation and adopts nothing.

FBS-vs-FBS 2022–2025, 2,998 games, 5,996 team rows. Gains are MAE reductions with block 95% intervals.

| Arm | Team-score MAE | Margin MAE | Total MAE | Step gain | Holm p | Gain over R0 | Placebo step gain |
| --- | ---: | ---: | ---: | --- | ---: | --- | --- |
| R0 | 9.458 | 13.519 | 12.839 | — | — | — | — |
| F3-A | 9.359 | 13.304 | 12.870 | +0.099 (+0.061 to +0.138) | 0.0015 | +0.099 (+0.061 to +0.138) | −0.003 (−0.007 to +0.002) |
| F3-B | 9.347 | 13.299 | 12.865 | +0.012 (−0.004 to +0.029) | 0.175 | +0.111 (+0.069 to +0.152) | −0.003 (−0.007 to +0.003) |
| F3-C | 9.347 | 13.293 | 12.868 | −0.000 (−0.011 to +0.009) | 0.524 | +0.110 (+0.069 to +0.151) | −0.001 (−0.002 to +0.001) |
| V5 | 9.585 | 13.345 | 13.490 | — | — | −0.128 (−0.246 to +0.002) | — |

- **F3-A** meets every retention condition: gain 0.099 ≥ 0.05, beats its placebo by 0.101 (+0.063 to +0.140), and improves in all four seasons (2022 +0.132, 2023 +0.100, 2024 +0.027, 2025 +0.138; the 2024 interval spans zero). Team-clustered interval +0.038 to +0.160.
- **F3-B** is unresolved: the upper bound 0.029 is above δ = 0.02 and the lower bound is below zero. Over its placebo +0.014 (−0.004 to +0.033).
- **F3-C** is closed: the upper bound 0.009 is below δ = 0.02. Finishing as specified adds less than the practical threshold on top of F3-B; this is not evidence of zero effect or about other finishing definitions. F3-C's cumulative gain over R0 does not make it eligible, because its own step was not retained.
- **Negative controls:** every shuffled measurement gained nothing over the preceding arm, so F3-A's gain depends on assigning `ppp` to the right teams and not on added terms. No placebo passed the V5 adoption rule. P-B passes its gain gate, and P-C its gain and season gates, as expected, because both keep the real earlier measurements; all placebos fail the early-season gate.

**Margin and total.** F3-A improves margin MAE over R0 by 0.216 (+0.125 to +0.307) and does not improve totals (−0.031, −0.116 to +0.048). Against V5 it is +0.041 on margin (−0.174 to +0.250, unresolved) and +0.620 on totals (+0.410 to +0.823), of which R0 already supplies 0.651. Frozen P3 margin MAE is 12.938, well below every arm here. Predicted team scores spread more (SD 7.03 against R0's 5.61; actual 13.38). Signed bias (forecast − actual) is +0.55 home and −0.73 away for F3-A, against +0.48 and −0.66 for R0.

**Early season.** Weeks 1–4: F3-A gains +0.098 over R0 (+0.037 to +0.170) but has higher team-score error than V5 (10.080 against 9.922, gain −0.158, −0.436 to +0.124) and higher margin error (15.17 against 14.55). Weeks 5 and later: +0.099 over R0 and +0.371 over V5 (+0.265 to +0.483). Teams with 0–1 earlier games get no correction (10.422 against R0 10.427, V5 10.307); from 2–3 games the gain over R0 is 0.18, then 0.12, 0.03 and 0.14 (4–5, 6–7, 8+).

**Other reporting.** FBS-vs-FCS shows no gain (9.433 against R0 9.422). Against Increment 4's success-rate forecast, F3-A is +0.042 (−0.004 to +0.091), no claim. SPA with R0 as benchmark gives p = 0.000 and MCS keeps F3-A, F3-B and F3-C while eliminating R0 and V5 (report only). F3-A coefficients are stable and positive in every fold (offense 3.1–3.5, defense 2.9–3.5 points per SD at full weight). Offense-only and defense-only refits each reach 9.419 (descriptive). In F3-C the `ppp` offense variance inflation is about 6.8 and the finishing coefficient is negative, so its individual coefficients should not be read.

**Rating movement, F3-A against R0** (descriptive)

| Rating | Median absolute change, all cutoffs | Final cutoffs | Median rank change | Mean SD, F3-A (R0) |
| --- | ---: | ---: | ---: | --- |
| `O` | 0.98 | 1.43 | 3 | 5.25 (3.82) |
| `D` | 0.83 | 1.12 | 3 | 4.71 (3.56) |
| `R` | 1.57 | 2.19 | 2 | 8.74 (6.49) |

At all cutoffs, 10% of team ratings move 9 or more national places in `R`; the largest changes are about 10 points (Georgia 2022 week 4 +10.4; UMass 2025 final −9.8). F3-B and F3-C move slightly more. Better game forecasts do not validate the wider rating scale; that is Phase C's test.

**What this does not show.** It does not establish adoption, confirmation, a better public power rating, or anything about possession-first rating construction, other scoring translations or possession-based strength estimation. No pace or volume claim is made.

## Amendments

### Amendment 1 (2026-12-14): implementation clarifications

Owner clarifications given with the implementation approval. They fix readings of the contract; no arm, threshold, population or control changes.

1. **PPP coverage.** The possession preflight measured opportunity creation, finishing and starting field position, not `ppp`. `ppp` coverage is established independently from its frozen Increment 3 definition. Availability parity with stage `possession-preflight-08c448d5813e` is required only for the three measurements that stage covered.
2. **Gate scope.** The activation coverage gate applies to the five predictive measure/unit pairs of F3-A to F3-C: `ppp` offense and defense, opportunity creation offense and defense, finishing offense. Defensive finishing stays closed; starting field position stays diagnostic.
3. **Gain orientation.** Every gain is comparator MAE minus candidate MAE: A over R0 = MAE(R0) − MAE(A); B over A = MAE(A) − MAE(B); C over B = MAE(B) − MAE(C); a candidate over its placebo = MAE(placebo) − MAE(candidate). A placebo's step gain is taken against the same preceding real arm as its candidate.
4. **Placebo donors.** Eligible donors are every FBS team with an active term at the cutoff, including teams without a game that week.
5. **Team identities.** Season-specific ridge entity maps are built from home and away appearances and verified: every FBS entity mapped once, one shared FCS entity, no unmapped or conflicting identity.
6. **Preflight design checks.** Before any look, every fold, arm and placebo design is checked from inputs only: full column rank, finite values, positive training SDs, usable rows, join integrity and valid permutations. No coefficient is fit and no performance is computed.
7. **SPA and MCS.** SPA uses R0 as benchmark against A, B, C and V5; MCS covers R0, A, B, C and V5. Every paired comparison uses the same matched games and block assignment.
