# V6 direction and model specification

- **Status:** Implemented
- **Created:** 2026-12-14
- **Planner:** Sol
- **Baseline:** Local `dev` at `61a1e9a0`.
- **Approval source:** Owner, 2026-12-14: "I approve `docs/plans/2026-12-14/v6-model-direction.md`, including all five final refinements" (centering; product identities separate from the reference architecture; simple power-rating benchmarks; rating update validation; legitimate simpler outcomes). The owner explicitly authorized implementation of the section 10 documentation work only. The [V6 research completion program](v6-research-completion.md) and the holdout [Task 4 amendment](../2026-11-12/05-holdout-replay-readiness.md#task-4-amendment-full-2026-export-draft-2026-12-13) remain separately pending. The approved [F3 possession preflight](../2026-12-13/possession-team-score-preflight.md) is unaffected and stays the next executable research task.
- **Implementation log:** `session_logs/2026-12-14/03-v6-model-specification.md`. Planning: `session_logs/2026-12-14/02-v6-model-direction-planning.md`.
- **Commit policy:** Separate planning commit (this Draft). After approval, a separate documentation commit for the specification and amendments on local `dev`.
- **Authority:** Once it exists, `docs/planning/v6-model-specification.md` is the canonical definition of V6 product requirements. This dated contract remains the record of how that specification was authorized and created. There must not be two competing definitions of V6.

**Work type:** Documentation and research planning only. No experiment, data access, scoring look, protocol threshold, model code or Production change.

## 1. Objective

Establish an authoritative definition of the intended V6 model before further structural forecasting experiments are declared.

> Stratum CFB V6 is a predictive college football rating and forecasting system. It expresses team strength in interpretable football points, explains the underlying sources of that strength, and produces accurate, independently validated game predictions.

V6 delivers four primary products:

1. **Predictive power ratings** that are useful independently of any particular game, line or prediction.
2. **Explanatory team profiles** that show why a team is rated where it is.
3. **Accurate game-level score projections**: expected team scores, margin and total.
4. **Calibrated probabilities and predictive distributions.**

Predictive validity and independent rating usefulness are required outcomes. Prefer a unified, interpretable architecture whenever it shows acceptable predictive equivalence under predeclared criteria. The specification defines required behavior and validation expectations. Controlled research chooses the statistical estimators.

Preserve all completed research results, approvals, exposure records and existing statistical safeguards.

## 2. Objective hierarchy

When objectives conflict, the higher priority wins.

| Priority | Objective | Requirement |
| --- | --- | --- |
| 1 | Predictive validity | The model demonstrates credible out-of-sample predictive performance. |
| 2 | Independent rating usefulness | Team ratings have meaningful football units and independent predictive value. |
| 3 | Interpretability | Users can understand what ratings represent and why forecasts differ from them. |
| 4 | Architectural simplicity | Prefer a unified model when the evidence supports comparable performance. |
| 5 | Additional sophistication | Introduce complexity only when it provides demonstrated incremental value. |

## 3. Fixed product requirements and open research questions

Worked examples and the additive reference architecture describe required *semantics*. They are not commitments to a particular estimator, weighting formula or solver.

| Fixed product requirements | Open research questions |
| --- | --- |
| Ratings expressed in football points | Which estimator produces the ratings |
| Standard neutral margin equals the rating difference | How measurements are converted into points |
| Interpretable offense and defense components | Which measurements enter the model |
| Independent rating validation | How much historical data to weight |
| Point-in-time reproducibility | How preseason priors are constructed |
| Explainable differences between ratings and game forecasts | Which contextual adjustments improve accuracy |
| Mathematically coherent outputs | Whether a unified or separate forecast performs best |

## 4. Mathematical requirements

The equations are written as plain text because the documentation site has no math renderer.

### 4.1 Definitions and centering

```text
μ    expected points scored by an average FBS team against an average FBS team
     under standardized conditions, as of the rating cutoff
O_i  offensive points added per game relative to the reference population
D_i  defensive points prevented per game relative to the reference population
R_i  overall power rating
```

- **Reference population:** the contemporaneous FBS teams at each rating cutoff, equally weighted.
- **Centering:** at each cutoff, `O` has an equally weighted mean of zero across the reference population, and so does `D`. Overall power `R` therefore also has a mean of zero. Zero means average strength.
- **Signs:** positive `O` means additional expected scoring. Positive `D` means expected points prevented.
- **Standardized conditions:** neutral venue, the common scoring environment `μ`, and no game-specific contextual adjustments.
- **Point-in-time rule:** `μ` and every conversion parameter use only information available at the forecast cutoff. Historical reconstruction cannot use eventual full-season scoring averages.
- Any conversion from possession efficiency to game points must be learned or specified from earlier available information and validated against future game outcomes. Multiplying efficiency by an arbitrary possession constant does not establish predictive validity.

### 4.2 Mandatory product identities

These hold for every V6 rating snapshot and every coherent game forecast, whatever the estimator.

```text
Component reconciliation:   R_i = O_i + D_i
                            (R_i = O_i + D_i + ST_i only after special teams is validated; section 8)
Standard neutral margin:    M_std(A, B) = R_A − R_B   (exactly)
Game score identities:      M = H − A_s     T = H + A_s
                            H = (T + M) / 2   A_s = (T − M) / 2
```

Here `H` and `A_s` are the expected home and away (or team A and team B) points. Ratings are expressed in interpretable point units. Each rating snapshot records its cutoff, model identity, reference population, uncertainty and evidence availability.

Any difference between the standard neutral margin and a final game forecast must be attributable either to documented context or to a separately identified forecasting model (section 7).

### 4.3 Mandatory reference architecture

The additive team-score equation is the **mandatory baseline architecture for comparison**:

```text
E[A] = μ + O_A − D_B
E[B] = μ + O_B − D_A
```

Derivation of the margin and total under standardized conditions:

```text
E[A] − E[B] = (μ + O_A − D_B) − (μ + O_B − D_A)
            = (O_A + D_A) − (O_B + D_B)
            = R_A − R_B

E[A] + E[B] = (μ + O_A − D_B) + (μ + O_B − D_A)
            = 2μ + O_A + O_B − D_A − D_B
```

The same offensive and defensive ratings that set the margin also produce a baseline total. Alternative scoring estimators remain eligible for research when they preserve the product identities in section 4.2. Otherwise they must qualify under the separate-forecast decision rule in section 7.

These equations assume the common standardized scoring environment. Actual possession volume, overtime, special teams and game-specific effects need explicit treatment outside that identity.

### 4.4 Worked example: same strength, different football (hypothetical)

The numbers are deliberately exaggerated, with `μ = 27`.

| | Offensive matchup | Defensive matchup |
| --- | --- | --- |
| Team A offense / defense | +15 / +2 | +2 / +15 |
| Team B offense / defense | +14 / +3 | +3 / +14 |
| Team A and Team B overall | +17 and +17 | +17 and +17 |
| Expected score A: `27 + O_A − D_B` | 27 + 15 − 3 = 39 | 27 + 2 − 14 = 15 |
| Expected score B: `27 + O_B − D_A` | 27 + 14 − 2 = 39 | 27 + 3 − 15 = 15 |
| Margin / total | 0 / 78 | 0 / 30 |

### 4.5 Style changes projections, not standardized strength (hypothetical)

Suppose a standardized projection is 35–25, so the rating difference is 10. A validated expected-possession-volume adjustment of 0.9 scales the projection to 31.5–22.5. The projected margin becomes 9 and the total 54, while the standardized rating difference stays 10. This is acceptable when the adjustment represents validated possession volume. A team does not appear better or worse because it plays slowly.

## 5. Model responsibilities

The future specification keeps these four concepts separate throughout.

| Concept | Responsibility | Examples |
| --- | --- | --- |
| Strength | Estimate underlying offensive, defensive and overall team ability. | Offensive power, defensive power |
| Style | Describe tempo, scoring environment and how a team plays. | Tempo, pass rate, explosiveness profile |
| Context | Account for independently validated game-specific conditions. | Venue, weather, availability |
| Uncertainty | Quantify confidence in estimated ability and variability in realized outcomes. | Prior weight, exposure, estimated variance |

It also keeps three measurement roles separate:

1. **Predictive inputs:** measurements with demonstrated incremental evidence.
2. **Explanatory statistics:** measurements that describe team performance or playing style. They may be useful to readers without improving forecasts.
3. **Résumé metrics:** measurements of accomplishment and schedule difficulty, such as strength of schedule and strength of record.

Uncertainty in latent team strength and game-outcome variability are separate statistical questions, and both are reported.

## 6. Power Rating Construction and Validation stage

A named research stage, placed after the F1 and F3 dispositions and before expected-score selection. It does not renumber existing research families or historical increments. Its future execution contract must include the items below.

**Simple benchmarks first.** Establish simple scores-only power-rating benchmarks: a regularized margin-based rating and, where feasible, an offensive/defensive decomposition. First assess whether the existing scores-only ridge benchmarks ([simple benchmarks contract](../2026-12-02/simple-benchmarks.md)) already satisfy these requirements, to avoid duplicate work. The stage must measure how much sophisticated football measurements and rating solvers add in prediction over these simple alternatives.

**Rating validation scorecard.** Use point-in-time historical weekly ratings and future outcomes only.

| Test | Question |
| --- | --- |
| Margin MAE and signed bias | How accurately and how evenly do rating differences predict future margins? |
| Calibration slope and intercept | Does one point of rating difference translate into about one point of actual advantage, without directional bias? |
| Rating-gap bands | Does the point scale hold for close games and large mismatches alike? |
| Offensive validity | Does offensive power predict future scoring against appropriately accounted-for defenses? |
| Defensive validity | Does defensive power predict future scoring prevention? |
| Early-season accuracy | Are preseason estimates and adjustment speed appropriate? |
| Stability and responsiveness | Are rating movements supported by new information? Lower movement is not inherently better. |
| Preseason-prior dependence | How much does each cutoff's rating rely on the prior, and how quickly does evidence take over? |
| Predictive value of updates | Do rating updates improve predictions of later games compared with the earlier rating? |
| Uncertainty calibration | Does stated confidence in team strength match observed forecast behavior? |
| Season robustness | Are results consistent across development seasons? |
| Comparators | How do the ratings compare with Operational V5, frozen P3 where eligible, and the simple benchmarks above? |

The stage also runs the predeclared comparison of forecast constructions in section 7.

Freeze the thresholds, practical non-inferiority margins, uncertainty methods, eligibility, tie-breaking and control decisions before evaluation. Failing to detect a difference does not by itself establish equivalence.

**Deliverables**

| Deliverable | Purpose |
| --- | --- |
| Historical weekly power ratings | Reproducible team strength through time |
| Offensive and defensive point components | Explain overall team quality |
| Standardized scoring baseline | The point reference level `μ` |
| Neutral-field projection function | Margins directly from ratings |
| Rating validation report | Independent predictive validity |
| Architecture comparison | The accuracy cost of interpretability |
| Forecast handoff | The selected model for downstream probability research |

## 7. Forecast constructions and decision rules

A future, separately approved comparison uses matched games and point-in-time historical folds. It compares the constructions against Operational V5, frozen P3 where eligible, and the simple benchmarks.

| Construction | Description | Evaluation purpose |
| --- | --- | --- |
| A. Pure power rating | Rating difference plus a validated venue adjustment | Independent rating accuracy |
| B. Rating with game context | Rating difference plus validated pregame adjustments | Incremental matchup information |
| C. Unrestricted forecast | Best eligible football-only model without additive rating constraints | Accuracy cost of the architectural constraints |

Decision order:

1. Validate the independent power rating.
2. Evaluate the additional value of contextual adjustments.
3. Compare the coherent forecast against unrestricted alternatives.
4. Prefer the unified architecture when it shows acceptable predictive equivalence under the declared rule.
5. Permit separate forecasts only when the additional accuracy is established, the ratings independently qualify, and the differences are explainable.
6. Preserve V5 as the operational fallback if no challenger meets the applicable gates.

| Research result | Decision |
| --- | --- |
| Ratings-based forecast performs best | Use the unified architecture. |
| Ratings-based forecast is comparable under a predeclared equivalence or non-inferiority test | Prefer the simpler unified architecture. |
| Unrestricted forecast is materially better and the ratings pass independent tests | Maintain both, with an explicit explanation of their differences. |
| Power ratings fail independent validation | Continue rating research; do not publish them as validated power ratings. |
| No challenger qualifies | Retain V5. |

"Materially better" must be defined numerically before the comparison, reflecting both statistical power and practical football significance.

**Legitimate outcomes.** A simpler qualifying architecture, a separate independently validated rating and forecast, or retention of V5 are each legitimate research outcomes. Sophistication is not an adoption requirement.

## 8. Special teams (deferred)

Special teams is reserved as a deferred, independently validated component. No special-teams implementation is authorized by this contract. Some special-teams value is already embedded elsewhere:

| Special-teams contribution | Potential overlap |
| --- | --- |
| Field goals | Offensive scoring and finishing |
| Punt and kick returns | Starting field position |
| Punt quality | Opponent offensive opportunities |
| Blocked kicks and return touchdowns | Non-offensive scoring |

A future investigation must resolve these questions, in order:

1. data availability and attribution;
2. separation from existing components;
3. opponent and opportunity adjustment;
4. repeatability and coverage;
5. incremental forecast improvement.

Only after that may the reconciliation extend from `R = O + D` to `R = O + D + ST`.

## 9. Research-to-product mapping

| Research area | Question | Contribution to V6 |
| --- | --- | --- |
| F1: Rating solver | How do we estimate underlying team ability? | Foundation of offensive and defensive power |
| F2: Football measurements | Which aspects of performance are sustainable and predictive? | What information drives team strength |
| F3: Possession and scoring | How does ability translate into expected points? | Point conversion, expected team scores and totals |
| Power rating construction | How do we express team quality in comparable game points? | The central public power rating and validation of its point scale |
| F4: Blending | Can complementary models improve predictions? | Better forecasts, preserving rating interpretability where possible |
| F5: Predictive distributions | How uncertain are game predictions? | Probabilities, distributions and intervals |
| Special teams | Can kicking and returns add reliable incremental value? | Potential third component of overall power |
| Holdout confirmation | Does the whole system generalize? | Evidence for adoption |

## 10. Documentation work for the follow-up session

This work begins only after the owner approves this contract.

### 10.1 Create `docs/planning/v6-model-specification.md`

- **A. Purpose and audience.** A football-first predictive rating system for readers who compare team quality, want to understand strengths and weaknesses, and evaluate expected game outcomes. Distinguish predictive strength, descriptive performance, résumé quality and post-forecast market comparison.
- **B. Rating semantics.** Sections 4.1–4.3 of this contract. Document how existing non-offensive scoring and field-position contributions are reconciled to avoid double counting.
- **C. Team profiles and explanatory measurements.** The three measurement roles. Document candidate measurements and their intended roles without requiring them in the estimator. Include illustrative offense, defense, overall and matchup tables, all labeled hypothetical.
- **D. Forecast architecture.** The relationships between ratings, standard neutral margin, context, scoring environment, expected scores and distributions. Cover the identities in section 4.2, the strength/style/context/uncertainty split, and the separate-forecast rule.
- **E. Uncertainty and probabilities.** Separate latent-strength uncertainty from outcome variability. Outputs: win probability, margin and total distributions, team-score distributions, intervals, upset probability and rating confidence. Preserve the [F5 contract](../2026-11-29/f5-predictive-distributions.md)'s fixed-mean and compatibility requirements.
- **F. Acceptance criteria.** Evidence for both independent rating usefulness (the section 6 scorecard) and game forecast performance. Numerical thresholds beyond the registered protocol (`conf/research/offseason_2027/protocol.yaml`) are set in separately approved experiment contracts before scoring.

### 10.2 Align existing documentation

- **[V6 roadmap](../../planning/v6-roadmap.md):** update the opening objective to the point-based rating and forecasting vision, and link the specification prominently. Add the research-to-product mapping and the Power Rating Construction and Validation stage. Keep historical execution decisions, and annotate the December 14 direction as an evolution of the December 2 team-score objective.
- **[V6 research program](../../planning/v6-research-program.md):** cross-reference the specification for the product requirements. The methodology and rationale stay.
- **[Ratings architecture design (2026-09-30)](../../research/v6-ratings-architecture-design.md):** add a note identifying its proposals as historical design and pointing readers to the specification for current intended behavior.
- **[Inputs and outputs](../../planning/v6-inputs-and-outputs.md):** add a conceptual `team_power_rating_v1` research interface. Its unit is one team at one forecast cutoff. It holds team identity, offensive and defensive point contributions, overall rating, an optional validated special-teams contribution, reference-population identity and `μ`, uncertainty, coverage and model provenance. Keep `forecast_parent_v1` intact, and explain how game forecasts reference team snapshots and account for differences from the neutral baseline.
- **[Checkpoints](../../planning/v6-checkpoints.md):** require each future experiment to state five things: which finished capability it informs; which component it changes; what evidence would justify retaining the change; whether it affects independent ratings, game forecasting or both; and which later decision depends on its result.
- **[Research completion contract](v6-research-completion.md):** amend this Draft in place, keeping its approval history and recording a dated rationale.
  - Keep Phase A and the approved possession preflight unchanged.
  - State F1's responsibility for strength estimation and F3's for scoring translation and expected team points.
  - Insert the Power Rating Construction and Validation stage after the F1 and F3 dispositions and before expected-score selection.
  - Expand Phase C to evaluate constructions A, B and C separately.
  - Keep F5 and holdout sequencing, subject to the revised model-selection handoff.
  - Keep the program's approval and the holdout Task 4 approval separate and pending.

Revised research sequence:

```mermaid
flowchart TD
    A[V6 model specification] --> B[Football measurement research]
    B --> C[F1 — Rating solver]
    B --> D[F3 — Possession and scoring]
    C --> E[Power rating construction]
    D --> E
    E --> F[Independent rating validation]
    F --> G[Expected-score selection and F4 blending]
    G --> H[F5 — Probability and uncertainty]
    H --> I[Finalist freeze]
    I --> J[2026 holdout confirmation]
    J --> K[2027 forward evaluation]
    L[Special teams research] -. Future validated contribution .-> E
    M[Holdout inventory] --> J
```

Text version of the diagram:

1. V6 model specification.
2. Football measurement research.
3. F1, the rating solver, and F3, possession and scoring, run in parallel.
4. Power rating construction. Special teams may join later, only if validated.
5. Independent rating validation.
6. Expected-score selection and F4 blending.
7. F5, probability and uncertainty.
8. Finalist freeze.
9. 2026 holdout confirmation, which also requires the holdout inventory.
10. 2027 forward evaluation.

Special teams, new provider acquisition, website implementation and production integration stay outside the documentation increment.

### 10.3 Validation and handoff for the follow-up session

- Update the plan index, MkDocs navigation and the session log.
- Run `git diff --check` and `uv run mkdocs build --strict`.
- Review every worked example for consistent arithmetic, signs, units and interpretation.
- Confirm that no scoring declaration, numerical protocol threshold, approved experiment, holdout permission or Production behavior changed.
- Commit separately on local `dev`. Do not push.

**Definition of done:** a new research session can identify the intended V6 end product, explain the role of every remaining experiment, state the mathematical guarantees of the rating system, and understand how independent rating accuracy will be tested before adoption.

## Appendix: owner direction (2026-12-14)

The examples are hypothetical. They illustrate semantics, not results or estimator choices.

**Principles.** Accuracy: demonstrably good predictions on unseen games. Interpretability: every headline rating has a clear football meaning. Usefulness: ratings inform about teams independently of a particular game, betting line or prediction. The finished product is judged against all three, in the priority order of section 2.

**Illustrative team profile (offense, hypothetical values)**

| Offensive measurement | Value | National rank |
| --- | --- | --- |
| Offensive power | +17.8 pts | 2 |
| Adjusted points per possession | 3.41 | 3 |
| Adjusted success rate | 49.8% | 5 |
| Adjusted EPA per play | +0.24 | 4 |
| Explosive play rate | 14.2% | 11 |
| Scoring opportunities per possession | 61.3% | 3 |
| Points per scoring opportunity | 5.21 | 8 |

**Illustrative game projection (hypothetical)**

| Component | Value |
| --- | --- |
| Team A power rating | +32.5 |
| Team B power rating | +22.5 |
| Standard neutral margin | +10.0 |
| Home-field adjustment | +2.5 |
| Validated matchup adjustments | −0.5 |
| Final predicted advantage | +12.0 |
| Team A / Team B expected points | 36.5 / 24.5 |
| Margin / total | 12.0 / 61.0 |

**Original V6 architecture diagram (2026-12-14)**

```mermaid
flowchart TD
    A[Historical football data] --> B[Football measurements]
    B --> C[Opponent adjustment]
    C --> D[Team strength estimation]
    E[Preseason information] --> D
    F[Prior performance and recency] --> D
    D --> G[Offensive power]
    D --> H[Defensive power]
    D --> I[Special teams research]
    G --> J[Overall power rating]
    H --> J
    I -. If validated .-> J
    J --> K[Neutral-field margin]
    G --> L[Expected scoring environment]
    H --> L
    K --> M[Game projection]
    L --> M
    N[Validated game context] --> M
    M --> O[Expected team scores]
    O --> P[Predictive distributions]
    J --> Q[Team rankings]
    B --> R[Team profiles]
    P --> S[Win probabilities and intervals]
    O --> T[Post-forecast market comparison]
```

Text version: football data feeds measurements, then opponent adjustment, then team strength estimation, which also draws on preseason information and on prior performance weighted for recency. Strength yields offensive and defensive power, plus special teams only if validated. These sum to the overall power rating, which sets the neutral-field margin and the team rankings. Offensive and defensive power also set the expected scoring environment. The margin, the scoring environment and validated game context combine into the game projection. The projection gives expected team scores, then predictive distributions, then win probabilities and intervals. Market comparison happens only after the forecast. Measurements also feed the team profiles directly.

**Document responsibilities**

| Document | Responsibility |
| --- | --- |
| V6 model specification (to be created) | What the finished model must accomplish |
| [V6 roadmap](../../planning/v6-roadmap.md) | Progress toward that model |
| [V6 research program](../../planning/v6-research-program.md) | Research methodology and rationale |
| [V6 research completion contract](v6-research-completion.md) | Ordered execution of the remaining research |
| Individual experiment contracts | Exactly how each experiment is conducted |
| `conf/research/offseason_2027/protocol.yaml` | Statistical and adoption requirements |

## Implementation results (2026-12-14)

- Created the canonical [V6 model specification](../../planning/v6-model-specification.md).
- Aligned these documents with it:
  - the [roadmap](../../planning/v6-roadmap.md): objective, research-to-product mapping, the new stage row and the revised sequence;
  - the [research program](../../planning/v6-research-program.md): direction note, Phase 3b and the mapping rows;
  - the [inputs and outputs](../../planning/v6-inputs-and-outputs.md): `team_power_rating_v1`, with `forecast_parent_v1` unchanged;
  - the [checkpoints](../../planning/v6-checkpoints.md): the five specification questions;
  - the [ratings architecture design](../../research/v6-ratings-architecture-design.md): historical-status note.
- Amended the [research completion contract](v6-research-completion.md) in place as its Amendment 1. It stays Draft, with approval pending.
- **Implementation choice:** inserting the new stage as Phase C relabels the old Phases C–E to D–F. The amendment records the mapping, so section 10.2's "expand Phase C" now refers to Phase D, expected-score selection.
- **Open questions recorded rather than decided** (specification section 11):
  - where possession volume lives;
  - the home-field form;
  - the absence of a rating-scale target in the registered protocol for 2026 confirmation;
  - which forecast feeds F5 when two are maintained;
  - FCS rating form.
- No experiment, data access, protocol threshold, model code or Production change.
