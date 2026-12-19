# V6 model specification

- **Status:** Authoritative. This is the canonical definition of the intended V6 model.
- **Created:** 2026-12-14
- **Authorized by:** [V6 model direction contract](../plans/2026-12-14/v6-model-direction.md), approved by the owner on 2026-12-14. The contract records how this specification was authorized. This page is what V6 must deliver. If they diverge, this page is corrected through a dated amendment and the contract is not edited.
- **Scope:** Product requirements, rating semantics, mathematical guarantees and the evidence needed for adoption. Estimator choices, numerical thresholds and authorization to score belong to individual experiment contracts. Statistical gates belong to the [research protocol](../plans/2026-11-12/02-offseason-research-protocol.md) (`conf/research/offseason_2027/protocol.yaml`).
- **Does not authorize:** any experiment, scoring look, data access, protocol change, model code change, website change or Production change.

**Document roles.** This page is *what* V6 must accomplish. The [V6 roadmap](v6-roadmap.md) records how far the work has progressed. The [V6 research program](v6-research-program.md) holds the methodology and rationale. The [research completion contract](../plans/2026-12-14/v6-research-completion.md) orders the remaining research. Individual experiment contracts set exactly how each experiment runs. The protocol holds the statistical and adoption requirements.

## 1. What V6 is

> Stratum CFB V6 is a predictive college football rating and forecasting system. It expresses team strength in interpretable football points, explains the underlying sources of that strength, and produces accurate, independently validated game predictions.

### 1.1 Products

| Product | What it gives the reader | Section |
| --- | --- | --- |
| **A. Predictive power ratings** | Overall, offensive and defensive team strength in points relative to an average FBS team, with uncertainty, reproducible at any historical cutoff. Useful without reference to any particular game, line or prediction. | 3 |
| **B. Team profiles** | Why a team is rated where it is: predictive inputs, explanatory statistics and résumé metrics, each clearly labeled. | 5 |
| **C. Game projections** | Expected team scores, margin and total, with the difference from the rating baseline explained. | 6 |
| **D. Probabilities and uncertainty** | Win probability, margin, total and team-score distributions, intervals, and confidence in each team's rating. | 7 |

Product letters identify outputs. In the [research sequence](v6-roadmap.md#from-predicted-scores-to-win-probability), **Phase D** selects the score forecast for **Product C**. **Phase E** uses that forecast to evaluate margin distributions and win probabilities for **Product D**.

### 1.2 Audience and the four kinds of claim

V6 serves readers who want to compare team quality, understand strengths and weaknesses, and evaluate expected game outcomes. Every published number makes one of four kinds of claim, and V6 keeps them apart:

| Kind | Question it answers | Examples |
| --- | --- | --- |
| Predictive strength | How good is this team going forward? | Power ratings, game projections |
| Descriptive performance | How has this team played, and in what style? | Adjusted success rate, explosiveness, tempo |
| Résumé quality | What has this team accomplished against its schedule? | Strength of schedule, strength of record |
| Post-forecast market comparison | How does the frozen forecast compare with the betting market? | Model-vs-line differences |

Markets never inform feature selection, fitting or model selection. They are compared only after football forecasts are frozen.

### 1.3 Objective hierarchy

When objectives conflict, the higher priority wins.

| Priority | Objective | Requirement |
| --- | --- | --- |
| 1 | Predictive validity | Credible out-of-sample predictive performance |
| 2 | Independent rating usefulness | Ratings have meaningful football units and independent predictive value |
| 3 | Interpretability | Readers understand what ratings represent and why forecasts differ from them |
| 4 | Architectural simplicity | Prefer a unified model when the evidence supports comparable performance |
| 5 | Additional sophistication | Complexity only with demonstrated incremental value |

Sophistication is never an adoption requirement. A simpler qualifying architecture, a separate but independently validated rating and forecast, or keeping Operational V5 are each legitimate research outcomes.

## 2. Fixed requirements and open research questions

The left column is settled. Research decides the right column. Worked examples and the additive reference architecture describe required *semantics*. They are not a commitment to any estimator, weighting formula, ridge regression or Bayesian solver.

| Fixed product requirements | Open research questions |
| --- | --- |
| Ratings expressed in football points | Which estimator produces the ratings |
| Standard neutral margin equals the rating difference | How measurements are converted into points |
| Interpretable offense and defense components | Which measurements enter the model |
| Independent rating validation before publication as validated ratings | How much historical data to weight, and how fast ratings move |
| Point-in-time reproducibility at every cutoff | How preseason priors are constructed |
| Explainable differences between ratings and game forecasts | Which contextual adjustments improve accuracy |
| Mathematically coherent outputs (section 4.2) | Whether a unified or separate game forecast performs best |

## 3. Rating semantics (Product A)

Equations are plain text because the documentation site has no math renderer.

### 3.1 Definitions

```text
μ    standardized scoring baseline: expected points scored by an average FBS offense
     against an average FBS defense under standardized conditions, as of the cutoff
O_i  offensive power: expected points per game team i adds on offense,
     relative to the reference population
D_i  defensive power: expected points per game team i prevents on defense,
     relative to the reference population
R_i  overall power rating
```

- **Units.** Expected points per game under standardized conditions. A 10-point difference in `R` means 10 points of expected margin under those conditions. V5's ratings were scoring efficiency per possession ([rating-system requirements](../modeling/rating_system_requirements.md), which remain the historical V5 semantics). In V6, per-possession efficiency is an input or an explanatory statistic, not the headline unit.
- **Signs.** Positive `O` means more expected scoring. Positive `D` means more points prevented. Both are "good when positive", so `R = O + D` reads naturally.
- **Standardized conditions.** A neutral venue, the common scoring environment `μ`, average possession volume, and no game-specific contextual adjustment.
- **Reference population.** The FBS teams in the season of the cutoff, equally weighted. FCS teams receive ratings on the same point scale when the estimator supports them, but they are excluded from the centering. FBS-vs-FCS results are always reported separately from the FBS-vs-FBS headline population.

### 3.2 Centering

At every rating cutoff:

```text
mean over reference population of O_i = 0
mean over reference population of D_i = 0
therefore mean of R_i = 0
```

Zero is average FBS strength. Centering is a reparameterization and never changes a forecast. Suppose an estimator produces an uncentered intercept `m`, offense `o_i` and points-prevented defense `d_i`, with means `ō` and `d̄` over the reference population. Set:

```text
O_i = o_i − ō     D_i = d_i − d̄     μ = m + ō − d̄
```

Then `μ + O_A − D_B = m + o_A − d_B` for every pair, so every expected score is unchanged. An estimator that reports defense as points *allowed* converts by sign: `d_i = −(points allowed effect)`.

### 3.3 Point-in-time rule

`μ`, the centering means, every conversion parameter (for example efficiency-to-points), every prior and every calibration use only information available at the forecast cutoff. A historical reconstruction cannot use eventual full-season scoring averages. A conversion from possession efficiency to points must be learned from, or specified with, earlier available information and validated against future game outcomes. Multiplying efficiency by an arbitrary possession constant does not establish predictive validity.

### 3.4 Rating snapshot

Each published or archived rating snapshot records:

- the cutoff;
- the model identity and code and input hashes;
- the reference population and `μ`;
- `O`, `D`, `R` (and `ST` once validated; section 8);
- the uncertainty of each component;
- evidence availability: completed games, prior weight and coverage.

The research interface is `team_power_rating_v1` ([inputs and outputs](v6-inputs-and-outputs.md)).

## 4. Mathematical guarantees

### 4.1 Mandatory reference architecture

The additive team-score model is the **mandatory baseline architecture for comparison**. Every candidate is compared against it.

```text
E[A] = μ + O_A − D_B
E[B] = μ + O_B − D_A
```

Under standardized conditions:

```text
margin  E[A] − E[B] = (μ + O_A − D_B) − (μ + O_B − D_A)
                    = (O_A + D_A) − (O_B + D_B)
                    = R_A − R_B

total   E[A] + E[B] = 2μ + O_A + O_B − D_A − D_B
```

The same components that set the margin also set a baseline total. So the decomposition carries information that the overall rating alone cannot.

Alternative scoring estimators remain eligible for research when they preserve the product identities in section 4.2. Otherwise they must qualify as a separate forecast under section 6.4.

**Existing evidence.** The frozen scores-only ridge benchmark ([simple benchmarks](../plans/2026-12-02/simple-benchmarks.md)) already fits team points as league intercept + own offense + opponent defensive points allowed + signed home advantage. That is this additive form, with defense in points-allowed sign and prior-anchored rather than FBS-centered effects. It is the first candidate for the simple benchmark in section 9.

### 4.2 Mandatory product identities

These hold for every V6 output, whatever the estimator:

```text
Component reconciliation:  R_i = O_i + D_i          (+ ST_i only after validation, section 8)
Standard neutral margin:   M_std(A, B) = R_A − R_B  (exactly)
Game score identities:     M = H − W     T = H + W
                           H = (T + M) / 2     W = (T − M) / 2
```

Here `H` and `W` are a game forecast's expected points for the two teams (home and away, or team A and team B at a neutral site). Margins are always oriented the same way as the forecast's `forecast_parent_v1` record (home minus away).

### 4.3 Worked example: same strength, different football (hypothetical)

The numbers are deliberately exaggerated, with `μ = 27`.

| | Offensive matchup | Defensive matchup |
| --- | --- | --- |
| Team A `O` / `D` | +15 / +2 | +2 / +15 |
| Team B `O` / `D` | +14 / +3 | +3 / +14 |
| `R_A`, `R_B` | +17, +17 | +17, +17 |
| `E[A] = 27 + O_A − D_B` | 27 + 15 − 3 = 39 | 27 + 2 − 14 = 15 |
| `E[B] = 27 + O_B − D_A` | 27 + 14 − 2 = 39 | 27 + 3 − 15 = 15 |
| Margin / total | 0 / 78 | 0 / 30 |

These examples are not centered on a 130-team population. Centering would shift `μ` and every component together without changing any expected score (section 3.2).

## 5. Team profiles and explanatory measurements (Product B)

### 5.1 Measurement roles

| Role | Definition | Requirement |
| --- | --- | --- |
| **Predictive input** | Enters the rating or forecast estimator | Demonstrated incremental out-of-sample evidence under an approved contract |
| **Explanatory statistic** | Describes performance or playing style | Clear definition, opponent adjustment where stated, coverage reported. No predictive claim. |
| **Résumé metric** | Describes accomplishment against the schedule | Clear definition. Never presented as predictive strength. |

A statistic can be valuable to readers without improving forecasts. A measurement's role is recorded explicitly and can change only through evidence. For example, adjusted offensive success rate was nominated by Increment 3 and advanced as an exploratory correction in Increment 4. That does not yet make it a V6 predictive input. See the [roadmap](v6-roadmap.md) for each measurement's current status.

### 5.2 Illustrative team profile (hypothetical values)

| Offensive measurement | Value | National rank | Role (illustrative) |
| --- | --- | --- | --- |
| Offensive power | +17.8 pts | 2 | Rating component |
| Adjusted points per possession | 3.41 | 3 | Predictive or explanatory, per evidence |
| Adjusted success rate | 49.8% | 5 | Predictive or explanatory, per evidence |
| Adjusted EPA per play | +0.24 | 4 | Explanatory |
| Explosive play rate | 14.2% | 11 | Explanatory |
| Scoring opportunities per possession | 61.3% | 3 | Predictive or explanatory, per evidence |
| Points per scoring opportunity | 5.21 | 8 | Explanatory |

A defensive profile mirrors this table. Profiles let readers tell an elite offense with an average defense apart from a balanced team with the same overall rating.

## 6. Forecast architecture (Product C)

### 6.1 Strength, style, context and uncertainty

| Concept | Responsibility | Examples | Where it enters |
| --- | --- | --- | --- |
| Strength | Underlying offensive, defensive and overall ability | `O`, `D`, `R` | Standardized ratings |
| Style | How a team plays and what scoring environment it creates | Tempo, pass rate, explosiveness profile | Scoring environment and profiles. Never `R`. |
| Matchup | How one team’s style interacts with the other’s strengths | Rush tendency against run defense, explosive plays against prevention | Game projection and outcome variability, subject to incremental validation |
| Context | Validated game-specific conditions | Venue, weather, availability | Game projection only |
| Uncertainty | Confidence in strength, and variability of outcomes | Prior weight, exposure, outcome variance | Rating uncertainty and predictive distributions |

A slow or fast team must not look better or worse because of its pace. Possession volume may change a game's projected scores, but not the standardized rating.

**No double counting.** If an estimator's `O` and `D` already absorb a team's typical possession volume, a separate style volume adjustment must not apply it again. Each rating or forecast contract declares where volume lives.

A team can face two equally strong defenses and project differently against each. Test the offense against the opponent’s defense in both directions. Separate each unit’s own contribution from the extra information in the pairing. A matchup can change the expected points, the range of likely outcomes, or both. The [E2 proposal](v6-matchup-and-game-environment.md) describes how to test these effects.

### 6.2 From ratings to a game projection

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

Text version:
1. Football data produces measurements, which are opponent-adjusted once, at the measurement layer.
2. Strength estimation combines them with preseason information and recency-weighted prior performance. It yields offensive power, defensive power and, only if validated, special teams.
3. Offensive and defensive power sum to the overall rating. The overall rating sets the neutral-field margin and the rankings.
4. Offensive and defensive power also set the expected scoring environment.
5. The margin, the scoring environment and validated game context combine into the game projection.
6. The projection gives expected team scores, then predictive distributions, then win probabilities and intervals.
7. Measurements also feed the team profiles. Market comparison happens only after the forecast.

### 6.3 Explaining the difference from the baseline

The standard neutral margin `R_A − R_B` is the baseline of every projection. Every difference between that baseline and a final forecast must be attributed to a documented context adjustment, a documented scoring-environment adjustment, or a separately identified forecasting model (section 6.4).

**Context example (hypothetical).** Team A, rated +32.5, hosts Team B, rated +22.5.

| Component | Value |
| --- | --- |
| Standard neutral margin, +32.5 − 22.5 | +10.0 |
| Validated home-field adjustment | +2.5 |
| Validated matchup adjustments | −0.5 |
| Final predicted margin | +12.0 |
| Expected points, with a projected total of 61.0 | 36.5 – 24.5 |

Check: `H = (61 + 12) / 2 = 36.5` and `W = (61 − 12) / 2 = 24.5`.

**Scoring-environment example (hypothetical).** A standardized projection of 35–25 has a standard margin of 10. A validated expected-volume factor of 0.9 scales it to 31.5–22.5. The projected margin is now 9 and the total 54, while the standardized rating difference stays 10. This is acceptable when the factor represents validated possession volume, and the 1-point difference is reported as a scoring-environment adjustment.

### 6.4 Forecast constructions and the separate-forecast rule

Research compares three constructions on matched games and point-in-time folds. It compares them against Operational V5, frozen P3 where eligible, and the simple benchmarks:

| Construction | Description | Purpose |
| --- | --- | --- |
| Construction A, pure power rating | `R_A − R_B` plus a validated venue adjustment | Independent rating accuracy |
| Construction B, rating with game context | Construction A plus validated pregame adjustments | Incremental matchup information |
| Construction C, unrestricted forecast | Best eligible football-only model without additive rating constraints | Accuracy cost of the architectural constraints |

| Research result | Decision |
| --- | --- |
| A ratings-based forecast (A or B) performs best | Use the unified architecture. |
| A ratings-based forecast is comparable under a predeclared equivalence or non-inferiority test | Prefer the simpler unified architecture. |
| Construction C is materially better and the ratings pass independent validation | Maintain both, and explain their differences explicitly. |
| Power ratings fail independent validation | Continue rating research. Do not publish them as validated power ratings. |
| No challenger qualifies | Retain Operational V5. |

"Materially better" and the non-inferiority margin are defined numerically, before the comparison, in the stage contract. They reflect both statistical power and practical football significance. Failing to detect a difference does not by itself establish equivalence.

## 7. Uncertainty and probabilities (Product D)

Two separate questions, reported separately:

- **Rating uncertainty:** how confidently we know a team's `O`, `D` and `R` at the cutoff. It is published with each rating and depends on prior weight and evidence.
- **Outcome variability:** how much a game's result varies given the forecast.

The outputs are:
- win probability;
- the margin distribution and the total distribution;
- individual team-score distributions, or a joint score distribution;
- prediction intervals;
- upset probability;
- rating confidence.

F5 builds distributions on a **fixed mean** from the selected forecast parent. It changes no point forecast and keeps the [F5 contract](../plans/2026-11-29/f5-predictive-distributions.md)'s compatibility requirements: score identities, verified earlier-season folds, and the double-counting guard when rating variance is propagated into outcomes. F3 owns the joint team-score interface. The current F3-A supplies expected scores only. F5 can consume a compatible joint law when available. The [E3 proposal](v6-matchup-and-game-environment.md#e3-joint-final-scores) describes the remaining work.

## 8. Special teams (reserved, deferred)

The reconciliation may extend from `R = O + D` to `R = O + D + ST` only after a separately approved investigation resolves these questions, in order:

1. data availability and attribution;
2. separation from existing components;
3. opponent and opportunity adjustment;
4. repeatability and coverage;
5. incremental forecast improvement.

Part of special-teams value is already inside `O` and `D`:

| Special-teams contribution | Potential overlap |
| --- | --- |
| Field goals | Offensive scoring and finishing |
| Punt and kick returns | Starting field position |
| Punt quality | Opponent offensive opportunities |
| Blocked kicks and return touchdowns | Non-offensive scoring |

Until then, non-offensive scoring and field-position effects stay wherever the selected estimator puts them. Each rating contract states where that is, so no contribution is counted twice. No special-teams implementation is currently authorized.

## 9. Acceptance criteria

V6 is adopted only with evidence for **both** independent rating usefulness and game forecast performance. Numerical thresholds beyond the registered protocol are frozen in separately approved experiment contracts before scoring.

### 9.1 Rating validation scorecard

The scorecard is run in the Power Rating Construction and Validation stage, with point-in-time weekly ratings and future outcomes only.

| Test | Question |
| --- | --- |
| Margin MAE and signed bias | How accurately and how evenly do rating differences predict future margins? |
| Calibration slope and intercept | Does one rating point mean about one point of actual advantage, without directional bias? |
| Rating-gap bands | Does the scale hold for close games and large mismatches alike? |
| Offensive validity | Does `O` predict future scoring after accounting for opposing defenses? |
| Defensive validity | Does `D` predict future points prevented? |
| Early-season accuracy | Are preseason estimates and adjustment speed appropriate? |
| Stability and responsiveness | Are movements supported by new information? Lower movement is not inherently better. |
| Preseason-prior dependence | How much does each cutoff rely on the prior, and how fast does evidence take over? |
| Predictive value of updates | Does the updated rating predict later games better than the earlier rating did? |
| Uncertainty calibration | Does stated rating confidence match observed behavior? |
| Season robustness | Are results consistent across development seasons? |
| Comparators | How do the ratings compare with Operational V5, frozen P3 where eligible, and the simple benchmarks? |

**Simple benchmarks first.** The stage first establishes scores-only power-rating benchmarks: a regularized margin-based rating and, where feasible, an offensive/defensive decomposition. It first checks whether the existing scores-only ridge (section 4.1) already meets these requirements, to avoid duplicate work. The stage measures how much sophisticated measurements and solvers add over these simple alternatives.

### 9.2 Game forecast evidence

- Team-score, margin and total accuracy, under the registered protocol gates and the selection safeguards carried by the research completion contract.
- Evidence that each contextual adjustment adds incremental value.
- Early-season and season-by-season results.
- Predictive interval calibration and the registered probability gates.
- A one-time 2026 holdout confirmation of frozen finalists.
- Adoption into Production through a separate promotion contract.

### 9.3 Standing guardrails

These come unchanged from the [research program](v6-research-program.md) and protocol:
- football-only inputs;
- development seasons 2015–2019 and 2021–2025, with 2020 and postseason excluded;
- FBS-vs-FBS as the headline population, with FBS-vs-FCS reported separately;
- earlier-season fitting for every transform, prior and calibration;
- opponent adjustment applied once, at the measurement layer;
- 2026 scored once;
- every completed look, exposure record and decision preserved.

## 10. How the research builds V6

| Research area | Question | Contribution |
| --- | --- | --- |
| F1: Rating solver | How do we estimate underlying team ability? | The estimator behind `O` and `D` |
| F2: Football measurements | Which aspects of performance are sustainable and predictive? | Which information drives strength, and each measurement's role (section 5) |
| F3: Possession and scoring | How does ability translate into expected points? | Point conversion, expected team scores, totals and the joint score distribution |
| Power rating construction and validation | How do we express team quality in comparable game points, and does that scale hold? | Product A, the scorecard (section 9.1) and the construction comparison (section 6.4) |
| F4: Blending | Can complementary forecasts improve predictions? | Better forecasts, preserving rating interpretability where possible |
| F5: Predictive distributions | How uncertain are game predictions? | Product D |
| Special teams | Can kicking and returns add reliable value? | A potential third component of `R` |
| Holdout confirmation | Does the whole system generalize? | Evidence for adoption |

The ordered sequence and its dependencies are in the [research completion contract](../plans/2026-12-14/v6-research-completion.md) and the [roadmap](v6-roadmap.md).

## 11. Open architectural questions

These are known and deliberately unresolved. Each is settled in the named contract before scoring, not by default.

1. **Where possession volume lives.** Either inside `O` and `D` (per-game estimation at the team's typical volume) or in a separate scoring-environment adjustment (per-possession strength times projected volume). Settled by the F3 and stage contracts (section 6.1).
2. **Home-field form.** Whether venue enters as one margin term or as separate score terms, and whether it varies by team or conference. Step 4D found that the stored neutral-site flag overshoots on neutral games. Settled by the stage contract.
3. **Rating validation in the 2026 holdout.** The registered protocol targets are margin, total, win probability and predictive distribution. It has no rating-scale target. Confirming the rating scorecard on 2026 needs a dated protocol amendment before any holdout scoring.
4. **Which forecast feeds F5 when two are maintained.** By default the published game forecast is the F5 parent and the ratings keep their own standard margin. The stage contract confirms this before the expected-score freeze.
5. **FCS ratings.** Whether FCS teams get individual ratings or a pooled class rating on the FBS scale (the current ridge uses one shared FCS unit).
