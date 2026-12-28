# V6 research program

> **Current ordering (2026-12-28).** Execution is paused. On resumption, start with the [W2 foundation and replay review](project-roadmap.md#foundation-and-replay-review). The project roadmap governs the order of work.


**Status:** Owner decisions recorded 2026-11-24 (Section 9); family F5 and diagnostic G1 added 2026-11-29, owner decisions on F5 recorded 2026-11-29 (Section 10); the owner directed that the program go ahead. Each experiment still needs its own approved contract. Documentation only: no code, model, configuration, data or production change is authorized by this page.
**Created:** 2026-11-24
**Scope:** the historical model research program under the [direction memo](direction-2026-11-14.md). It covers the research tracks, the experiments, how statistical significance is judged, and how correlation is kept apart from causation.

**December 2 execution order.** The owner selected pregame team scores as the V6 goal and brought forward the historical pooled team-score diagnostic from family F3. Increment 1 can use the existing V5 states once the contract's preflight passes. The roadmap sequences later work and records dependencies. The registered adoption rules and the December 13 holdout close continue to apply. [V6 roadmap](v6-roadmap.md) · [Increment 1 contract](../plans/2026-11-19/pooled-team-score-totals-diagnostic.md)

**December 14 model direction.** The owner approved the [V6 model specification](v6-model-specification.md) as the authoritative definition of what V6 must deliver: point-based power ratings, team profiles, game projections and probabilities, with independent rating validation. This page keeps the methodology and rationale. Where they differ on product requirements, the specification governs. It adds a power rating construction and validation stage (Phase 3b below) and leaves every family, registered threshold and owner decision on this page unchanged.

## December 19 roadmap review

The original F1–F5 designs below preserve the research questions as proposed. F1 closed without a survivor. F3-A supplied a scoring correction, and F4’s equal blend with V5 became the Phase D research forecast. The Phase E contract resolves the earlier F5 parent wording and preserves the restriction on adoption. See the [current roadmap](v6-roadmap.md).

The [matchup proposal](v6-matchup-and-game-environment.md) revisits the [earlier measurement and pace tracks](../research/v6-alternative-tracks-2026-11.md) through a direct comparison of individual effects and interactions. Clock coverage remains unresolved. The original joint-score objective remains open for a later cycle. Neither proposal changes the active F5 experiment.

## 1. Purpose and authority

This page sequences work that already exists and supersedes none of it. Every experiment still needs its own approved contract under `docs/plans/` before it runs. If this page and a source below disagree, the source wins and this page is corrected.

Sources this program joins:

- [V5 baseline audit and analysis framework](../plans/2026-11-14/01-v5-baseline-audit-and-analysis-framework.md): the baselines, the frozen candidate P3, and the null results for the totals head (step 4C) and the venue flag (step 4D).
- [V6 methodology survey](../research/v6-methodology-survey-2026-11.md): public rating systems, measured power, data feasibility.
- [V6 alternative research tracks](../research/v6-alternative-tracks-2026-11.md): Track 1 (joint solver), Track 2 (combined efficiency signal), Track 3 (totals from pace and efficiency).
- Diagnostics first drafted on 2026-11-19: [adjusted YPP](../plans/2026-11-19/adjusted-ypp-predictive-diagnostic.md), [pooled team-score totals](../plans/2026-11-19/pooled-team-score-totals-diagnostic.md), the [totals drive sample](../modeling/offseason_totals_drive_sample.md), and the forecast-weather pilot in the [two-week preparation plan](../plans/2026-11-19/model-head-start.md).
- [Probabilistic modeling research (2026-11-29)](../research/probabilistic-modeling-2026-11.md): win-probability and score-distribution methods, probes P1 to P6, and the source list for F5 and G1.
- [Offseason research protocol](../plans/2026-11-12/02-offseason-research-protocol.md) and `conf/research/offseason_2027/protocol.yaml`: the approved gates.

Standing guardrails (owner, 2026-11-19): football-only inputs (policy label L1), 2020 excluded everywhere, postseason excluded from training, calibration and scoring, 2026 reserved for one-shot confirmation.

## 2. Starting position

All figures are regular-season games, 2022 to 2025, and are copied from the cited source rather than recomputed.

| Item | Value | Source |
|---|---|---|
| Operational V5, FBS-vs-FBS margin MAE | 13.34 (13.35 in the stage table) over 2,998 games | [audit](../plans/2026-11-14/01-v5-baseline-audit-and-analysis-framework.md), "Benchmark population" section |
| Operational V5, FBS-vs-FBS total MAE | 13.49 | same |
| Frozen P3, FBS-vs-FBS margin MAE | 12.94 | audit, frozen P3 section |
| Priors-only, FBS-vs-FBS margin MAE | 14.07 | audit, "Benchmark population" section |
| Training-mean constant, FBS-vs-FBS total MAE | 13.56 | [3-track document](../research/v6-alternative-tracks-2026-11.md), Track 3 ablation table |
| V5 predicted-total SD / correlation with actual totals | 1.57 (against 16.90 actual) / +0.164 | [survey](../research/v6-methodology-survey-2026-11.md), executive summary |
| V5 versus priors-only through stage 3 | Stages 0 to 3 are no better than priors; stage 1 is 14.62 against 13.23 | audit; 3-track document, Track 1 diagnosis |
| Step 4C (totals head) | No shrinkage or sum form lifts the total; best gain 0.02 against a 0.20 bar | survey, reconciliation section |
| Step 4D (venue flag) | Overshoots the neutral bias; no evidence of an effect | survey, reconciliation section |

**Sigma classes** (sigma is the standard deviation of the per-game absolute-error difference against Operational V5; [survey measurement, 2026-11-19](../research/v6-methodology-survey-2026-11.md)):

| Candidate class | Target | sigma | Minimum detectable gain at 3,483 games |
|---|---|---|---|
| Near-identical variants of V5 | margin | 1.35 to 1.38 | 0.07 |
| One first-boundary variant | margin | 4.06 | 0.186 |
| Structurally different (historical V5, priors-only, snapshot replica) | margin | 8.3 to 8.6 | 0.48 to 0.51 |
| Structurally different | total | 1.5 to 2.0 | 0.08 to 0.10 |

## 3. Review findings that shape the program

1. **Power, not ideas, is the binding constraint.** The protocol bar is a 0.20 margin MAE gain. A structurally different margin model has sigma 8.3 to 8.6, so a 0.20 gain needs about 20,000 games and the minimum detectable gain is 0.48 to 0.51. Track 1 and Track 2 are structurally different, so under the current gate they will most likely come back "not significant" even if they are better. Totals comparisons are well powered (minimum detectable gain about 0.1). The protocol forbids loosening a threshold after 2026 residuals have been viewed, and some have been, so a non-inferiority gate is not available. The program raises power instead:
   - Select measurements on high-power intermediate targets, such as rest-of-season adjusted efficiency, with thousands of team-weeks.
   - Pool rolling-origin evidence over every season with at least three earlier training seasons (2018, 2019, 2021 to 2025), labelled exploratory.
   - Prefer blends and candidates that stay close to V5, which have low sigma, where their gain is real.
   - Measure sigma and declare the minimum detectable effect before every run.
2. **Running the tracks in sequence compounds selection bias.** Track 2 starts from the Track 1 winner and Track 3 reuses the Track 1 and 2 solver, and each step selects on 2022 to 2025, which the audit already examined. Amendment 3 requires freezing candidate families and the finalist rule before the next evaluation batch. The program declares every family and its bounded arms up front and records each scoring run in a ledger.
3. **The 2026 holdout is partly used.** Weeks 0 to 6 were scored for B1s, B3 and P1 to P4 (protocol amendment 7). The holdout preflight also found that all 610 pinned Week 7 quote rows were received after the forecast cutoff, and the exporter rejects the manifest (session log `session_logs/2026-11-19/01-model-head-start.md`). That needs an owner contract decision before export. 2026 can confirm at most a small, pre-declared set of new finalists, so the program caps it at 3, applies a Holm correction across them, and treats 2027 as the forward test.
4. **There is no simple baseline built only from scores and priors.** The benchmark ladder has a constant, priors-only, V5, P3 and Closed V6. It has no scores-only ridge regression anchored on priors (the style of Massey and SRS) and no Elo with a margin-of-victory term. If V5's possession machinery cannot beat a model built from scores and priors, that changes the whole question, and both baselines are cheap.
5. **The 3-track design omits things strong systems do** (Section 4): separate offense and defense shrinkage, turnover-luck neutralization, soft down-weighting of garbage time, decay tuned on predictive likelihood, a prior whose weight fades but never reaches zero, blending, and a variance model for interval coverage.
6. **Correlation versus causation needs an explicit standard.** The YPP Stage A diagnostic is correlational, and the audit already notes that conference-tier terms cannot be separated from prior quality. Section 5 defines an evidence hierarchy and requires each arm to declare where its gain should appear.

## 4. Lessons from strong rating systems

Tags follow the survey: `[PC]` primary-current, `[PH]` primary-historical, `[S]` secondary or inferred. Where the survey already holds the claim, the tag is the survey's. Rows marked `[S]` here come from the planning session's reading of public pages and have **not** been re-verified for this page; treat them as hypotheses.

| System | Unit | Opponent adjustment, prior and decay, garbage time | What V6 should take |
|---|---|---|---|
| SP+ (ESPN) `[PC]` | Points per game; offense, defense, special teams | Per-factor adjustment; preseason weight fades weekly; recruiting about 1 to 2% in 2026 per the survey; garbage-time rule not found | Keep returning production, ablate recruiting; points-scale units; a luck adjustment `[S]` |
| FEI `[PC]` glossary | Scoring advantage per non-garbage possession | Drive-level; formula not retrievable | Possession-based unit with a non-garbage filter |
| ESPN FPI `[PC]` | Expected points per game per unit | Bayesian regression per unit; prior weight declines, never zero; blowout effects capped | Prior weight that fades but never reaches zero; a cap on blowout influence |
| Massey, Sagarin `[S]` | Points; least squares on scores | Linear system with a prior or ridge term (the Massey theory page describes least squares) | The scores-only ridge baseline (Phase 1) |
| KenPom `[PH]` | Multiplicative efficiency per possession | Tempo-free; preseason prior regressed on earlier seasons; prior weight fades | Multiplicative form as a named totals arm; prior as a regression |
| Barttorvik `[S]` | Efficiency per possession | Down-weights safe-lead possessions rather than cutting them | Soft garbage-time weighting arm |
| FiveThirtyEight and nfelo Elo `[PC]`/`[S]` | Elo points | Margin multiplier `ln(|margin|+1)` damped by rating gap; reversion between seasons | Elo with margin-of-victory baseline (Phase 1) |
| Glickman and Stern `[PH]` | State-space strength | Season reversion plus weekly drift; Glickman (2001) adds stochastic variances | Dynamic solver variant with two variance components |
| Dixon and Coles `[PH]` | Poisson scores | Time-decay weight, decay parameter chosen by predictive performance | Tune decay on predictive likelihood, not in-sample fit |
| DVOA `[S]` | Value over average per play | Turnover weight reduced because turnovers predict poorly | Turnover-luck neutralization arm |

**Conflicts recorded as found.** A 2025 secondary article gives SP+ recruiting weight about 14% and returning production about 60%, while the survey's 2026 ESPN reading gives recruiting about 1 to 2% (it was 20 to 25% before). The program follows the survey's `[PC]` reading and ablates recruiting rather than assuming either.

**Unverified.** SP+ and FEI formulas, Sagarin and Massey internals as applied to football, KenPom and Barttorvik formulas (pages not retrievable or only read through summaries), PredictionTracker's independent MAE, and whether SP+ or FPI use a learned bridge. FiveThirtyEight found offense more stable than defense `[S]`; the program treats that as a hypothesis to measure on this project's data (Phase 2).

## 5. Evidence hierarchy: correlation versus causation

| Rung | What it is | What it can claim | What it cannot claim |
|---|---|---|---|
| E0 | Descriptive association (correlation, rank correlation) | A pattern exists in the sample | Anything about prediction or cause |
| E1 | Reliability: split-half and week-to-week stability | The measurement is stable enough to carry signal | That the signal predicts outcomes |
| E2 | Incremental predictive validity: out-of-sample partial R² over `ppp` on the rest-of-season target | The input adds information beyond the incumbent, out of sample | That it improves game-level MAE, or that it causes anything |
| E3 | Controlled ablation: one change at a time, everything else fixed, same resample indices, predicted locus confirmed | The closest this project gets to "this component produces the gain" | A causal effect in the football sense |
| E4 | Paired out-of-sample test on headline seasons against the protocol gates | The candidate beats the comparator on the claimed target | Fresh-data performance (2022 to 2025 is already examined) |
| E5 | One-shot 2026 confirmation of frozen finalists | Performance on a season not used for selection | Anything about a candidate that was tuned after seeing 2026 |
| E6 | 2027 forward test | Genuine prospective performance | n/a |

Rules:

- **Adoption needs E4 or higher.** E0 to E2 only prioritize which experiments to run.
- **Predicted locus.** Each arm declares before running where its gain should appear (for example, stages 0 to 3 for a tiered prior). A gain that shows up outside its declared locus counts against the candidate, since it suggests the gain is noise or an unrelated artifact.
- **Confounding is named, not assumed away.** Conference-tier terms and prior quality are entangled (audit); any tier-based arm reports its effect with the prior held fixed.
- **Market data (policy level L2) is never on the ladder.** It is a post-freeze monitoring view only.

## 6. Statistical toolkit

| Tool | Use | Not for |
|---|---|---|
| Season-week block bootstrap, two-sided 95% (protocol amendment 2) | **Primary gate** | Dependence from the same teams across weeks (omitted by design) |
| Game-level interval | Sensitivity, already declared | Gating |
| Team-clustered interval | Sensitivity for total-MAE gates; the survey measured team design effects of 1.4 to 1.9 for totals | Gating, until an amendment says so |
| Diebold-Mariano with HAC variance (variance that allows correlation over time) `[S]` | Sensitivity on the loss-difference series | Nested models |
| Clark-West `[S]` | Nested arms (for example, T1-A inside T1-B), because Diebold-Mariano misbehaves when one model nests the other | Non-nested comparisons |
| Hansen's SPA (max-statistic test of whether the best of K candidates beats the benchmark) | One report per family | Naming which candidate won |
| Model Confidence Set `[S]` | Which candidates are indistinguishable from the best | Testing against V5 |
| Holm correction | Across the 2026 finalists | Exploration |
| Sigma and minimum detectable effect, declared before each run | Stop if the effect that would matter is below the detectable size | Retroactive justification |
| Common random numbers (same resample indices across arms) | Keeps cross-arm dependence in the max-statistic | n/a |
| Negative-control arm (shuffled within-season evidence or a placebo input) | Calibrates how often pure noise clears the gate | n/a |
| Proper scores: Gaussian CRPS beside MAE, calibration slope, 90% coverage in 87% to 93% | Distribution quality | Replacing the MAE gate |

## 7. Program phases

No time estimates; each phase starts when its predecessor's output exists and the owner approves its contracts.

### Phase 0: prerequisites

- The 2026 holdout export and its hash, plus the owner's decision on the Week 7 cutoff violation.
- The decision on score-attribution rule R4 plus the quarter-line check ([direction memo](direction-2026-11-14.md), item 10).
- The research bucket (`CFB_R2_LAB_*`), tracked in the [backlog](offseason-2027-backlog.md).
- A read-only mirror of `6a-rebuild-w5-20261007-r2`: observations, terminal, byplay, and the clock columns from drives and plays (as the 3-track document specifies), with SHA-256 receipts.
- An experiment ledger: run ID, commit, protocol hash, family, arm, look count.

### Phase 1: benchmark ladder

Add two cheap baselines next to the constant, priors-only, V5, P3 and Closed V6: a scores-only prior-anchored ridge (Massey and SRS style) and an Elo with a margin-of-victory term. The result says whether V5's possession machinery earns its complexity, and it sets the floor every later candidate must clear.

### Phase 2: signal studies (E0 to E2, read-only)

Folds in the adjusted YPP Stage A diagnostic and adds:

- Offense versus defense stability.
- Turnover-luck components.
- Hard-cut versus soft-weighted garbage time.
- Stability of pace, `seconds_per_play` and `pass_rate`, and their incremental validity for totals.
- Finishing (points per scoring opportunity) and how much of it regresses toward the mean.

Output is a ranked list of measurement inputs. No adoption follows from this phase.

### Phase 3: structural families (E3 to E4)

Each family is declared with bounded arms, predicted locus and minimum detectable effect before any run.

- **F1, solver:** Track 1 arms T1-A, T1-B and T1-C. Add separate `lam_off` and `lam_def` values (the design already has both but does not say they should differ), decay tuned on predictive likelihood, and a dynamic variant with two variance components. **Stretch arm (offline only):** a full Bayesian state-space rating model (PyMC, NumPyro or Stan) with posterior rating uncertainty. It needs a measured compute budget on the real data before it is scoped; no runtime was found in the literature ([probabilistic modeling research](../research/probabilistic-modeling-2026-11.md), Sections 4.6 and 7).
- **F2, measurement:** Track 2. The arms come from Phase 2's ranking, not a fixed list, and add arms for turnover-luck neutralization and soft garbage-time weighting.
- **F3, totals:** runs in parallel with F1 and F2, not after them. Start with the pooled team-score diagnostic already drafted, which closes the structure question cheaply. Then the Track 3 ladder T3-A to T3-D, with the KenPom-style multiplicative form as a named arm. **Deliverable owned here: the joint team-score distribution** (the pooled team-score track), which should allow regime-dependent covariance (probe P4: home and away errors are nearly uncorrelated overall, but margin and total errors couple when the predicted gap is large, and in overtime). F5 consumes this distribution and does not own it.
- **F4, blending:** an equal-weight blend of V5 or P3 with the F1/F2 winner, then a weight fitted on earlier seasons only. Low sigma means this family is the most likely to clear the gate. The variance model that was here (uncertainty growing with rating gap and stage) moved to F5-B, so F4 now holds only blending.
- **F5, probabilistic layer** on a fixed `mu` from the F1 to F4 winner (or Operational V5 if none is adopted). F5 starts only after the F1 to F4 winner is chosen (owner, 2026-11-29). F5 changes the predictive distribution and leaves margin and total MAE unchanged by construction. The evidence base is the [probabilistic modeling research](../research/probabilistic-modeling-2026-11.md); the MDEs below come from its probe P6(b) (fixed V5 `mu`, constant sigma against a stage-and-gap-binned sigma, FBS-vs-FBS, scored 2023 to 2025, n = 2,264, quoted at n = 2,998).

  | Arm | What it does | Predicted locus | MDE slot (log loss / Brier / CRPS) |
  |---|---|---|---|
  | F5-A | `Phi(mu/sigma)` baseline with the stored rolling-origin sigma | Reference: log loss 0.561, slope 1.06, 90% coverage 92.4% | n/a (comparator) |
  | F5-B | Heteroscedastic sigma (moved from F4): early stages, large predicted gaps, FCS involvement | Stages 0 to 2 (residual SD about 19 against 16 later) and FCS-involved games | 0.0023 / 0.0008 / 0.022. The simple binned form measured -0.0005 / -0.0002 / +0.016, inside the MDE |
  | F5-D | Discrete margin distribution and key numbers by simulation | Margins within 3 points (observed 17.5% against 12.4% under the Gaussian) | Slot to be set from a P6-style run on the discrete model before it runs |
  | F5-E | Posterior-predictive simulation of rating variance, with the D10 double-counting guard (the empirical outcome variance already contains rating uncertainty) | Early stages, where rating variance is largest | Slot to be set from a P6-style run before it runs |
  | F5-R | Out-of-sample win-probability recalibration (Platt or temperature, fit on earlier seasons) | Mid-range probabilities (middle deciles). **Measured null; not a finalist candidate** | Measured out of sample: Platt 0.0005 worse on log loss and 0.0001 better on Brier; temperature 0.0013 worse on log loss |

  F5-C is intentionally unused: the joint team-score distribution moved to F3. Every F5 candidate must also pass non-regression on margin and total MAE (unchanged by construction) and keep 90% coverage in 0.87 to 0.93. The new targets and gates are in protocol amendment 18 (applied 2026-11-29). The 2026 holdout allows at most 2 probabilistic finalists in total. Under F5-B, displaying FCS-involved win probabilities requires a separate FCS sigma and an FCS mean term first.
- **G1, postgame win expectancy (deserved-win probability):** a box-score model fit strictly on prior seasons (point-in-time), run first as a **diagnostic**. Its benchmark is the CFBD postgame win probability (log loss 0.24 to 0.29, accuracy 87 to 90%, 2022 to 2025, all completed games), whose spread use is unclear, so it is a diagnostic benchmark and never an input (approved diagnostic-only; CFBD postgame win probability is a benchmark, never an input). Any use as a rating input goes through the F2 turnover-luck arm under the same leakage guard.

### Phase 3b: power rating construction and validation (added 2026-12-14)

After the F1 and F3 dispositions and before expected-score selection, this phase does four things. It establishes scores-only power-rating benchmarks; the Phase 1 ridge comes first if it qualifies. It constructs point-in-time power ratings from the survivors. It runs the specification's rating scorecard. And it compares construction A (pure rating plus venue), construction B (with validated context) and construction C (unrestricted forecast). Thresholds and non-inferiority margins are frozen in its own contract before evaluation. [Specification](v6-model-specification.md) · [Research completion Phase C](../plans/2026-12-14/v6-research-completion.md)

### Phase 4: checkpoint

The direction memo's "repair V5 or reopen the architecture" decision, taken from the family-level SPA results. Then freeze at most 3 finalists per target.

### Phase 5: confirmation

Score 2026 once with Holm across the finalists (the probabilistic targets form a separate Holm family of at most 2 finalists); refit through 2026; then post-freeze closing-line monitoring (L2) on the Weeks 12 to 15 near-kickoff captures. 2027 is the forward test, alongside P3's existing forward test.

## 8. How existing documents map to the phases

| Existing item | Place in this program |
|---|---|
| Adjusted YPP diagnostic (Draft) | Phase 2, Stage A (E0 to E2) |
| Pooled team-score totals diagnostic (approved December 2) | Phase 3, F3, first step |
| Totals drive sample | Phase 2 input for finishing and opportunity; F3 inputs |
| Forecast-weather pilot | F3, T3-D; stays modular, never blocks T3-A to T3-C |
| Track 1 | F1 |
| Track 2 | F2 |
| Track 3 | F3 |
| Joint team-score distribution (pooled team-score track) | F3 deliverable; F5 consumes it |
| Heteroscedastic sigma (was in F4) | F5-B |
| Probabilistic layer: baseline, discrete margin, posterior-predictive simulation, recalibration | F5-A, F5-D, F5-E, F5-R (F5-C unused) |
| Full Bayesian state-space rating model | F1 offline stretch arm |
| Postgame win expectancy | G1, diagnostic first; rating input only through the F2 turnover-luck arm |
| In-game win probability | Not in this program; deferred in the [backlog](offseason-2027-backlog.md) |
| Frozen P3 | Comparator in every family; forward test in 2027 |
| [V6 model specification](v6-model-specification.md) (2026-12-14) | Product requirements every phase serves |
| Power rating construction and validation (2026-12-14) | Phase 3b |
| Special teams (reserved, 2026-12-14) | Deferred; needs its own investigation before any rating component |
| Backlog section B items (priors, venue, garbage-time rule, offense-evidence input) | Phase 2 and F1/F2 arms; venue stays closed per step 4D |

## 9. Owner decisions (2026-11-24)

1. **Comparator (amendment 1):** Operational V5. Applied in the protocol.
2. **Week 7 cutoff violation:** reset the Week 7 market quotes only, using the latest earlier quotes that meet each game's cutoff; stale lines are acceptable and missing coverage stays missing. Week 7 stays in the export. Recorded in the [holdout contract](../plans/2026-11-12/05-holdout-replay-readiness.md).
3. **R4 scoring rule:** approved as the next-model rule, with the quarter-line check; a contract is still needed to implement it and re-derive the 2025 terminal table and priors. Recorded in the [score attribution investigation](../modeling/score_attribution_investigation_2026.md).
4. **Amendments 12 to 17:** all six applied, in the protocol and `protocol.yaml`.
5. **Finalist cap:** 3 per target, with Holm correction.
6. **Blending family:** counts as V6. The owner expects a new architecture will probably still be needed but does not require one; the Phase 4 checkpoint therefore reports blend results and architecture results separately.

## 10. Owner decisions (2026-11-29)

1. **Amendment 18 (new targets `win_prob` and `predictive_distribution`):** applied to the [protocol](../plans/2026-11-12/02-offseason-research-protocol.md) and `protocol.yaml`. Adoption needs the 95% season-week block interval to exclude zero and a point gain of at least 0.0025 log loss (`win_prob`) or 0.025 CRPS points (`predictive_distribution`), the sigma-only MDE.
2. **2026 holdout:** a separate family with at most 2 probabilistic finalists in total across both new targets, with Holm across them. F5-R is a measured null and is not a finalist candidate; the likely finalists are continuous-stage sigma and the discrete key-number and overtime arm.
3. **Recalibration-slope band:** 0.85 to 1.15, confirmed against the measured baseline of 1.059. A tighter band risks rejecting a calibrated model on single-season noise (about 750 games).
4. **FCS-involved games:** FBS-vs-FBS is the headline probability population, matching MAE. Public display of FCS-involved win probabilities requires a separate FCS sigma and an FCS mean term first.
5. **Order of work:** F5 waits for the F1 to F4 winner. The current `Phi(mu/sigma)` is already calibrated on FBS-vs-FBS, so a 2022 to 2025 selection look is not spent on it now.
6. **Postgame win expectancy (G1):** approved as diagnostic-only first: a point-in-time box-score model benchmarked against CFBD postgame win probability. CFBD is never an input.
7. **In-game win probability:** confirmed deferred to the backlog.

Also: local `dev` stays unpushed until Sunday's weekly automation window is clear.

## 11. Sources

Source documents are linked in Section 1. External references below were gathered while planning on 2026-11-24 and were **not re-fetched** when this page was written; verify before citing outside the project. Tier tags: see Section 4. Anything not already in the survey's source list is tagged `[S]`.

- Massey, least-squares theory page: https://www.masseyratings.com/theory/ls.htm `[S]`; Massey method notes: https://maherou.github.io/Teaching/files/CS317/masseyMethod.pdf `[S]`
- KenPom ratings glossary and methodology: https://kenpom.com/blog/ratings-glossary/ and https://kenpom.com/blog/ratings-methodology/ `[PH]` (glossary was only readable as a snippet in the survey); preseason-prior posts: https://kenpom.com/blog/?p=578 `[S]`
- FiveThirtyEight NFL methodology: https://fivethirtyeight.com/methodology/how-our-nfl-predictions-work `[PC]`; Elo introduction: https://fivethirtyeight.com/features/introducing-nfl-elo-ratings `[PC]`
- nfelo analysis: https://www.nfeloapp.com/analysis/whats-the-best-nfl-game-grade/ `[S]`
- ESPN SP+ 2026 and 2025 preseason articles (survey sources): https://www.espn.com/college-football/story/_/id/48306284/2026-college-football-sp+-rankings-138-fbs-teams and https://www.espn.com/college-football/story/_/id/45966848/college-football-2025-preseason-sp+-rankings `[PC]`; on3 summary of 2025 SP+ weights: https://www.on3.com/teams/texas-longhorns/news/is-texas-overrated-underrated-or-properly-rated-by-sp `[S]` (source of the conflicting 14% and 60% figures)
- Glickman 2001, https://informahealthcare.com/doi/abs/10.1080/02664760120059219 `[PH]`; Koopmeiners 2012, https://www.degruyterbrill.com/document/doi/10.1515/1559-0410.1422/html `[PH]`
- Dixon and Coles time-weighting and related decay sources, and Diebold-Mariano, Clark-West, Model Confidence Set and Barttorvik T-Rank FAQ: cited from memory, not fetched `[S]`
- FTN and DVOA pages: https://ftnfantasy.com/?p=23354 `[S]`
- Hansen 2005 (SPA), https://scilit.com/publications/3acb201045eb64ffec5aeeb2043454cc `[PH]`
