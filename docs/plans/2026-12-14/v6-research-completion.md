# V6 research completion plan — Structural experiments through 2026 confirmation

- **Status:** Approved through Amendment 1; phases A–E are complete and look 13 (E2) was scored 2026-12-20. [Amendment 2](#amendment-2) executed as the E2 program (additive-only improvement; interaction closed). Phase F is governed by protocol amendments 19 to 21 and the [V6 completion contract](../2026-12-20/v6-completion-contract.md); the declaration, one-time scoring and promotion are not authorized.
- **Created:** 2026-12-14
- **Planner:** Sol
- **Baseline:** Local `dev` at `4934d334`.
- **Approval source:** Owner, 2026-12-14: "I approve the amended V6 research completion program … This approval includes Amendment 1, the revised six-phase research sequence, and all four proposed defaults in Section 4." The program approval sets direction and sequence only; each scored experiment still needs its own approved contract. The holdout Task 4 amendment stays separately pending.
- **Implementation log:** Each increment records its own under its own contract. Planning: `session_logs/2026-12-14/01-v6-research-completion-planning.md`.
- **Commit policy:** Separate planning commit. Each scored research increment uses its own approved execution contract.
- **Amendments:** [Amendment 1 (2026-12-14)](#amendment-1-2026-12-14-align-with-the-v6-model-specification) aligns this program with the [V6 model specification](../../planning/v6-model-specification.md) under the approved [model direction contract](v6-model-direction.md). The owner approved the amended program on 2026-12-14.

## 1. Objective and research boundaries

Determine whether a new football-only forecasting architecture can produce more accurate pregame team scores, margins, totals and predictive distributions than Operational V5.

Complete both the F3 possession-based scoring investigation and the F1 rating-solver investigation before freezing the expected-score parent. Preserve V5 as the fallback throughout.

All experiments will follow the registered research protocol (`conf/research/offseason_2027/protocol.yaml`).

- Develop on 2015–2019 and 2021–2025, excluding 2020 and postseason games.
- Use 2022–2025 regular-season FBS-vs-FBS games for headline comparisons. Report FBS-vs-FCS separately.
- Require point-in-time inputs and earlier-season fitting, including transformations, priors and calibration.
- Apply opponent adjustment once, at the measurement layer.
- Keep markets outside feature selection, fitting and model selection.
- Preserve the seven completed scoring looks and their decisions.
- Make no changes to Production, Neon activation, V5 bundles or public predictions.

The program succeeds when it produces a defensible model-selection decision, including a documented V5 fallback if challengers fail.

**What the program builds (Amendment 1).** The [V6 model specification](../../planning/v6-model-specification.md) defines the end product: point-based predictive power ratings (`R = O + D`, with the standard neutral margin equal to `R_A − R_B` exactly), team profiles, coherent game projections and calibrated distributions. Forecast accuracy against V5 remains necessary but is not sufficient. The program must also show whether the power ratings are independently useful (Phase C), and how much predictive accuracy, if any, the rating constraints cost (Phase D).

## 2. Implementation sequence

### Phase A — Establish research readiness

**A1. Execute the approved F3 possession preflight.**

Use the existing [possession team-score preflight contract](../2026-12-13/possession-team-score-preflight.md) unchanged.

Produce two deliverables.

- Weekly coverage tables for opportunity creation, offensive and defensive finishing, and starting field position across all ten development seasons. Compare both approved missing-value treatments and report prior-game bands of 0–1, 2–3, 4–5, 6–7 and 8+.
- A game-level discrepancy receipt for all 24 quarantined overtime games, independently identifying whether overtime occurred, whether regulation scores are recoverable and whether overtime plays are available.

Apply the approved minimum support thresholds of 70% pooled and 50% within each band. Defensive finishing remains coverage-only.

Preserve valid final-score observations when overtime plays are missing. Require separate approval before changing shared overtime facts or certified labels.

This phase consumes zero scoring looks and reads no 2026 rows.

**A2. Prepare the 2026 holdout inventory independently.**

Obtain separate approval for the [December 13 Task 4 amendment](../2026-11-12/05-holdout-replay-readiness.md#task-4-amendment-full-2026-export-draft-2026-12-13), then implement it as an isolated research task.

- Recover the complete final-close manifest lineage and exclude descriptive EPA-only revisions.
- Inventory Weeks 0–15, including explicit provenance for Weeks 0–6.
- Verify availability timestamps for every football input against its forecast cutoff.
- Preserve Week 7, replace late market observations only with proven eligible earlier quotes, and leave unavailable quotes missing.
- Generate the inventory twice and verify identical hashes.
- Record unresolved timing evidence by week and input.

Distinguish a reproducible inventory from a confirmation-eligible holdout. Missing football-input timing proof blocks confirmation. Missing market coverage does not.

Use the approved local export location once the amendment is approved. Track durable R2 research storage as a separate infrastructure dependency.

No 2026 forecasts, residuals, performance comparisons or candidate metrics may be produced during inventory preparation.

### Phase B — Complete structural model research

**B1. F3 — Possession-based expected team scores.**

*Responsibility (Amendment 1):* F3 owns scoring translation. It decides how opponent-adjusted efficiency and scoring opportunities become expected team points, totals and the joint team-score distribution, and where possession volume lives (in `O` and `D`, or in a separate scoring-environment adjustment; specification section 6.1). The additive team-score reference `μ + O_A − D_B` is the mandatory baseline architecture for comparison.

After reviewing the coverage and overtime receipts, prepare a dated execution contract for a bounded efficiency experiment.

The proposed initial comparison is:

| Arm | Purpose |
|---|---|
| Operational V5 | Incumbent |
| Scores-only ridge | Simple predictive benchmark |
| Additive team-score reference | Isolate the team-score architecture |
| Possession efficiency | Estimate scoring from opponent-adjusted possession efficiency |
| Efficiency + opportunity creation | Test incremental scoring-opportunity information |
| Efficiency + opportunity creation + offensive finishing | Test incremental conversion information where supported |

Freeze supported arms before scoring. Use the preflight results to exclude unsupported measurements, retain starting field position as context and preserve defensive finishing's closed status.

Evaluate offensive and defensive contributions separately where applicable. Require matched-game comparisons, shuffled-input controls and an explicit explanation of which information each arm adds.

Only consider clock tempo after completing the efficiency comparison. Venue, weather and alternative garbage-time rules remain separate follow-up hypotheses that require their own declarations.

If coverage prevents a defensible possession experiment, record F3 as coverage-limited with the evidence and owner decision before closing that branch. Do not silently substitute a different experiment.

**B2. F1 — Rating-solver architecture.**

*Responsibility (Amendment 1):* F1 owns underlying strength estimation. It decides how offensive and defensive ability are estimated from observations, priors and recency, with uncertainty, at every cutoff. Its survivors supply the `O` and `D` estimators that Phase C turns into point-based power ratings.

Prepare a separate contract that isolates changes to rating estimation from changes to football measurements.

Contract (approved 2026-12-16 for implementation and the non-scoring preflight only): [F1 prior-anchored joint rating solver](../2026-12-15/f1-rating-solver.md). The preflight ran on 2026-12-16 and [awaits owner review](../2026-12-15/f1-rating-solver.md#preflight-results-2026-12-16-non-scoring).

| Arm | Change |
|---|---|
| F1-A | Joint prior-anchored ridge using V5 possession observations and existing priors |
| F1-B | F1-A with population-aware tier priors and explicit FCS treatment |
| F1-C | F1-B with an incremental population-aware forecast bridge |

Evaluate separate offensive and defensive regularization and temporal decay using earlier-season validation only. Freeze the search space, selection procedure and compute budget before evaluation.

Prioritize early-season margin accuracy, rating stability and team-score accuracy. Compare against Operational V5 and frozen P3 on matched games.

Defer Bayesian state-space models, additional recruiting inputs, coaching changes and dynamic variance extensions until the bounded solver comparison establishes a reason to pursue them.

F1 planning can proceed while F3 is being audited. Neither family may use the other's evaluation results to change a previously registered hypothesis without a dated amendment.

**B3. Common experiment requirements.**

Before each scoring look:

- Freeze candidate definitions, controls, expected location of improvement, primary claims, minimum detectable effects and stopping rules.
- Verify baseline parity, historical coverage, input hashes and earlier-fold availability.
- Commit the declaration and register the evaluation in the shared ledger.
- Use common season-week bootstrap samples, 2,000 replicates and the registered seed.
- Report paired intervals, game-level sensitivities, team-clustered totals, SPA/MCS family results and negative controls.

Record advance, close, defer or amend decisions for each family. A passing placebo prevents adoption on that evidence.

### Phase C — Construct and validate power ratings (added by Amendment 1)

**Completed 2026-12-17.** [Phase C scorecard and disposition](../2026-12-17/phase-c-power-ratings.md#results-and-decision-december-17-2026). Neither rating validated. Phase D may consider unrestricted expected-score forecasts only.

Begin after both structural families have recorded their dispositions. Prepare a dated execution contract for the Power Rating Construction and Validation stage defined in the [specification](../../planning/v6-model-specification.md#9-acceptance-criteria).

1. **Simple benchmarks first.** Establish scores-only power-rating benchmarks: a regularized margin-based rating and, where feasible, an offensive/defensive decomposition. First assess whether the frozen scores-only ridge from the [simple benchmarks](../2026-12-02/simple-benchmarks.md) already qualifies once re-expressed as centered, points-prevented components. It already fits intercept + own offense + opponent defense + home role. Avoid duplicate work.
2. **Construct candidate ratings** from the eligible F1 and F3 survivors. Use point-in-time weekly snapshots (`team_power_rating_v1`), centered on the contemporaneous FBS population, with uncertainty.
3. **Validate the ratings** with the specification's scorecard: margin MAE and signed bias, gap calibration slope and intercept, close-game and mismatch bands, offensive and defensive validity, early-season accuracy, stability and responsiveness, preseason-prior dependence, the predictive value of updates, uncertainty calibration, season robustness, and comparison with Operational V5, frozen P3 and the simple benchmarks. Measure what sophisticated measurements and solvers add over the simple benchmarks.
4. **Freeze before evaluation:** thresholds, practical non-inferiority margins, the numerical definition of "materially better", uncertainty methods, eligibility, tie-breaking and controls. Failing to detect a difference does not establish equivalence.

Record a disposition for the ratings: validated, not validated (continue rating research and do not publish as validated ratings), or not attempted with a reason. A rating that fails validation does not by itself block the expected-score selection in Phase D, but it removes constructions A and B from the unified-architecture path.

### Phase D — Select and freeze expected scores

**Completed 2026-12-18.** [Phase D results](../2026-12-18/phase-d-expected-score-selection.md#results-and-decision-december-18-2026): look 11 selected the equal blend of F3-A and V5 as a provisional research parent; Amendment 16 blocks adoption. `forecast_parent_v1` export validated.

**Contract:** [Phase D full-lifecycle contract](../2026-12-18/phase-d-expected-score-selection.md) (frozen 2026-12-18).

Begin after Phase C has recorded the rating disposition.

Run one newly declared expected-score selection round containing eligible F1 and F3 survivors, Operational V5 and a bounded F4 blending comparison.

- Include an equal-weight blend of eligible structural forecasts and V5.
- Permit a fitted blend only when its weights are estimated entirely from earlier folds.
- Keep frozen P3 as a historical comparator and preserve its separate 2027 forward test.
- Do not reopen the rejected look 7 composite or automatically advance its runner-up.
- Evaluate the three forecast constructions of the specification separately (Amendment 1): construction A, the pure rating difference plus validated venue; construction B, construction A plus validated context; and construction C, the best eligible unrestricted football-only forecast. Apply the specification's decision table. Prefer a unified construction that is non-inferior under the frozen rule. Keep a separate forecast only when it is materially better and the ratings passed Phase C.

Use team-score MAE as the development selection objective. Carry forward the previous selection round's proposed safeguards into the new contract.

| Gate | Requirement |
|---|---|
| Team-score improvement | Positive lower bound of the paired 95% block interval against V5 |
| Seasonal stability | No individual season worse by more than 0.10 MAE on team score, margin or total |
| Early-season stability | No pooled Weeks 0–4 regression on those three targets |
| Negative control | Winner must demonstrate incremental value over its matched placebo |
| Historical qualification | At least three eligible earlier seasons for every headline distribution-fitting fold |

Among eligible candidates, select the lowest team-score MAE. Resolve statistically unresolved comparisons using margin MAE, then total MAE, followed by a fixed candidate order declared before scoring.

If no challenger qualifies, freeze Operational V5.

Produce the versioned `forecast_parent_v1` handoff with keyed pregame forecasts, home and away means, margin and total means, cutoff provenance, fit-through dates, historical fold availability and code/input hashes.

Verify the identities between team scores, margin and total. Keep scoring outcomes in a separate keyed dataset.

### Phase E — Evaluate predictive distributions

Execute the existing [F5 predictive-distribution contract](../2026-11-29/f5-predictive-distributions.md) after the expected-score freeze. The [Phase E execution contract](../2026-12-18/phase-e-predictive-distributions.md) (2026-12-18) states that the parent is the frozen Phase D research parent (the equal F3-A/V5 blend) with Operational V5 as the protocol comparator, and holds the dated amendments P1–P9.

Verify genuinely earlier-season forecasts for 2015–2019 and 2021, documenting unavailable warm-up rows and explicitly checking the 2022 fitting boundary.

Evaluate the registered candidates.

- **F5-A** — Constant uncertainty reference.
- **F5-B** — Uncertainty varying with completed games and predicted margin.
- **F5-D** — Discrete football-margin distribution incorporating common scoring margins and overtime.
- **F5-E** — Posterior uncertainty only when the selected parent supplies valid variance or draw provenance.

Consume a compatible F3 joint team-score distribution as a reference when available. Its absence blocks only that comparison.

Preserve the frozen point forecasts exactly.

Apply the registered 0.025 CRPS improvement floor, positive paired interval, calibration slope of 0.85–1.15 and 90% interval coverage of 87–93%. Report log loss, Brier score, distribution width and the registered 0.0025 log-loss benchmark.

Freeze up to two eligible probabilistic finalists under the existing ranking rule. Exclude the recalibration null.

**Outcome (2026-12-19, look 12).** Finalist B (variable-scale Gaussian); A not V5-eligible (slope 1.158), D failed its incremental rules (Holm-adjusted p 0.075), E deferred. `parent_adoption_status: blocked_by_amendment_16`: no operational adoption or holdout eligibility. Details: [Look 12 results](../2026-12-18/phase-e-predictive-distributions.md#look-12-results).

**Clarification (2026-12-19).** The phrase "no holdout eligibility" above means that neither the Phase D blend nor B has **authorized** Phase F eligibility today; independent confirmation eligibility is a separate Phase F governance decision (P7). Amendment 16 and the disposition are unchanged.

The optional [E2 review](#amendment-2) would occur here only if approved. Phase E’s frozen results would remain intact.

### Phase F — Confirm on the 2026 holdout

Prepare and approve a separate one-time scoring contract after development concludes.

Require all of the following before accessing candidate performance.

- Confirmation-eligible, reproducible 2026 inventory.
- Frozen model definitions, candidate hashes, fitting rules, hypotheses and comparison populations.
- At most three eligible finalists per margin or total target.
- At most two probabilistic finalists across the separate probability family.
- Documented prior Weeks 0–6 exposure and exclusion of previously exposed B1s, B3 and P1–P4 candidates, including contaminated composites.
- Verified deterministic execution and a scoring receipt that prevents accidental repeat evaluation.
- If the rating scorecard is to be confirmed on 2026, a dated protocol amendment registering that target before any holdout scoring (the registered targets are margin, total, win probability and predictive distribution).

Score eligible finalists once. Apply Holm correction within the registered target families. Report paired uncertainty, calibration, seasonal and early-week constraints, coverage and candidate-specific failures.

Do not fill unused finalist slots merely to reach the cap. If a family has no eligible challenger, record that outcome.

After confirmation, preserve the results before any refitting. Refit eligible models through 2026 without changing previously frozen modeling choices. Retain P3's separate 2027 forward test.

Any Production adoption requires a separate promotion contract covering integration, verification, publication and rollback.

## 3. Validation and completion criteria

Each implementation session must include focused tests, deterministic evidence checks, `make check`, `git diff --check` and strict documentation validation.

Required cross-program tests include:

| Scenario | Expected behavior |
|---|---|
| 2020, postseason or unauthorized 2026 input | Refused |
| Future game or play added to historical inputs | Earlier forecasts unchanged |
| Missing overtime play sequence | Valid certified final remains usable |
| Missing historical fold | Dependent distribution claim blocked |
| Negative control passes | Adoption blocked |
| Missing holdout football timing evidence | Confirmation blocked |
| Repeated holdout scoring attempt | Refused |
| No qualifying challenger | V5 retained |
| Rating snapshot whose components do not sum to `R`, or whose FBS means are not zero | Refused |
| Game forecast whose margin differs from `R_A − R_B` without an attributed context, environment or separate-model term | Refused |
| `μ` or conversion parameters fitted with information after the cutoff | Refused |
| Ratings fail the Phase C scorecard | Not published as validated ratings |

Update the research roadmap, relevant contract Results, experiment ledger and session log after each increment. Preserve original declarations and require dated approval for material amendments.

The program is complete when every structural family has a documented disposition, the power ratings have a validation disposition, the expected-score parent is frozen, probability candidates are evaluated, and the one-time holdout decision is recorded or explicitly blocked by unresolved evidence.

## 4. Decisions and assumptions

**Confirmed during this planning session**

- Both F3 and F1 must be investigated before expected-score selection closes.
- The 2026 inventory should be prepared early after separate amendment approval.
- This planning horizon extends through finalist selection and holdout testing.

**Owner direction (2026-12-14, approved in the [model direction contract](v6-model-direction.md))**

- V6 is defined by the [model specification](../../planning/v6-model-specification.md). This program executes the research that builds it.
- A power rating construction and validation stage precedes expected-score selection.
- A simpler qualifying architecture, a separate validated rating and forecast, or keeping V5 are each legitimate outcomes.

**Defaults (proposed during planning, approved by the owner on 2026-12-14)**

- Bound the initial F3 research to efficiency, opportunity creation and supported offensive finishing.
- Bound F1 to the three solver variants described above.
- Reuse the previous expected-score selection safeguards in the new declaration.
- Defer additional feature families and expensive Bayesian extensions unless the initial structural evidence justifies another round.

This program contract establishes sequence and decision boundaries. Individual experiment contracts retain responsibility for numerical specifications, frozen arms, power calculations and authorization to score.

## 5. First implementation handoff

The first execution task is already approved. No additional research design is needed before starting it.

```text
You are Terra. Use the repository-local implement-plan skill and
implement the approved contract at:

docs/plans/2026-12-13/possession-team-score-preflight.md

Implement the coverage audit and overtime discrepancy receipt
exactly as approved, including the 70% pooled and 50% in-band
support thresholds.

No forecast, no scoring look, no 2026 row, no changes to
repeatable_signals.py, build_overtime_facts.py or src/.

Record the results, run the required validation, and commit
locally. Do not push.

Conclude with the evidence needed to design the F3 team-score
experiment and decide whether shared overtime facts need amendment.
```

## 6. Amendments

### Amendment 1 (2026-12-14): align with the V6 model specification

**Rationale.** After this Draft was written, the owner approved the [model direction contract](v6-model-direction.md). It defines V6 as a point-based rating and forecasting system rather than only a more accurate forecast. The original sequence would have selected an expected-score parent without ever testing whether the ratings mean what they claim, so this amendment adds that test and the architecture comparison.

**Changes.**
- Section 1 states what the program builds.
- B1 and B2 now state the F3 and F1 responsibilities.
- A new Phase C, power rating construction and validation, comes after the F1 and F3 dispositions.
- Expected-score selection evaluates constructions A, B and C separately.
- Validation scenarios and completion criteria cover the rating identities.
- The holdout requirements note that confirming the rating scorecard on 2026 would need a protocol amendment.

**Phase relabel.** Old Phase C (expected-score selection) is now Phase D. Old Phase D (predictive distributions) is now Phase E. Old Phase E (2026 holdout) is now Phase F. Phases A and B keep their letters. Forecast constructions are always written "construction A/B/C" so they are not confused with phase letters.

**Unchanged.**
- Phase A, including the approved F3 possession preflight and its handoff in section 5.
- The Task 4 amendment path.
- F5 sequencing, now Phase E, which waits on the Phase D handoff.
- The registered statistical thresholds and the selection safeguards.
- The proposed defaults in section 4.
- This amendment did not itself change the contract's status; the owner approved the amended program later on 2026-12-14.

### Amendment 2

**Draft, revised 2026-12-19. Research direction approved (A1–A5); execution not authorized.** Full analysis: [E2 planning review, revision 3](../2026-12-19/e2-matchup-interaction-review.md). The approved A–F order and Section 4 defaults continue to govern.

**Reason.** The Phase D blend improves expected scores on development games. The control also improved on V5. These comparisons leave open whether matching offensive tendencies to defensive strengths adds information. Phase E holds the means fixed and does not resolve that question.

**Approved research direction.**

- The frozen Phase D blend is the primary reference; the metric is team-score MAE.
- One joint hypothesis covers the three interactions (I1–I3).
- At most one registered E2 look.
- Finalist B stays frozen as the probability benchmark; no parameter is transferred to it.
- Tempo and matchup uncertainty are deferred; E3 belongs to the next cycle and has no look allocated here.

**Preflight-first sequence.** Each step needs its own owner decision.

1. A [non-scoring feasibility contract](../2026-12-19/e2-feasibility-contract.md) (revision 2; approved 2026-12-19 for non-scoring execution).
2. Owner approval of that contract.
3. Non-scoring preflight and synthetic sensitivity study.
4. Owner decision on whether to proceed.
5. An E2 execution contract and declaration.
6. Look 13, under separate authorization.

**Governance ladder.** Statistical eligibility, incremental predictive contribution, research finalist selection, independent confirmation eligibility (a separate Phase F contract only), production adoption (a promotion contract that resolves Amendment 16). No candidate has authorized Phase F eligibility today.

**Sealed holdout.** If nothing qualifies, the record states that no confirmation evaluation occurred, V5 is retained, 2026 is not declared spent, and P3's 2027 forward test is kept.

**Boundaries.** Preserve Phase D, Amendment 16, Phase E P1–P9 and look 12. A changed mean requires its own earlier forecasts and calibration. Keep Task 4 approval, Phase F exclusions, finalist caps, Holm families, the single holdout evaluation and P3's 2027 forward test intact. Future Phase G production evaluation still requires a separate promotion contract.
