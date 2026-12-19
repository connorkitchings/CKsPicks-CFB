# V6 matchup and game environment

**Roadmap proposal · December 19, 2026.** Phase E is complete, and the research direction was approved on 2026-12-19; see the [E2 planning review](../plans/2026-12-19/e2-matchup-interaction-review.md) and [Amendment 2](../plans/2026-12-14/v6-research-completion.md#amendment-2) (draft). This proposal authorizes no data acquisition, implementation, scoring or holdout access.

## What could change a prediction?

Imagine two defenses that allow the same opponent-adjusted points per possession. One stops the run well but gives up long passes. The other has the opposite profile. Would a run-heavy offense score differently against them? If so, does the difference survive after accounting for each team's individual strengths?

A matchup can affect both **where the score is centered** and **how often each outcome occurs**. More possessions give teams more chances to score. Explosive plays might produce a different mix of close games and blowouts from long, steady drives. These effects need testing in both directions, including how the other offense fares against the first team's defense.

| Hypothetical matchup | Expected score | Expected margin | Win probability |
| --- | ---: | ---: | ---: |
| Fewer scoring opportunities, narrower range of margins | 20–16 | +4 | 60% |
| More scoring opportunities, wider range of margins | 41–35 | +6 | 60% |

These are illustrative distributions. A high total alone tells us neither the spread of margins nor the win probability. The [worked example](v6-inputs-and-outputs.md#expected-margin-and-win-probability) shows one way these probabilities can coincide. Different shapes can also give different chances of winning at the same average margin and variance.

## E2-A. Establish what we can measure

Start with a non-scoring inventory. For each measure record the definition, source and version, eligible plays, missingness by season and team, exposure, availability at the weekly cutoff and overlap with current predictors. Verify historical coverage separately from display coverage. Use only information available before the forecast, including for the estimate of each team's likely play selection.

| Evidence | Consequence for the proposed work |
| --- | --- |
| [V5](../modeling/v5_status.md) already measures opponent-adjusted scoring efficiency. [F3-A](../plans/2026-12-14/f3-possession-team-score.md#results) retained offensive and defensive points-per-possession corrections. | Keep the [Phase D blend](../plans/2026-12-18/phase-d-expected-score-selection.md#results-and-decision-december-18-2026) as the fixed reference. Do not repeat opponent adjustment or credit the interaction for existing efficiency. |
| [Overall success rate](../plans/2026-12-13/success-rate-ridge-comparison.md#results) added a small, uneven gain over scores-only ridge. The ratings lab already computes rush and pass splits in `measurements.py`. | Verify the splits, including sacks, ambiguous plays and small samples. An overall gain does not establish a matchup effect. |
| Rush/pass explosiveness and the [20-yard play rate](../modeling/measurement_catalog.md) use different definitions. | Document frequency and magnitude separately. Check whether either adds information beyond efficiency. |
| Earlier possession counts had little correlation with final totals. [Pinned sources lack clock fields](../plans/2026-12-02/repeatable-signals-brief.md). | Clock tempo remains untested. Record the data gap without substituting possession counts for seconds per play. |
| F3 opportunity creation was inconclusive and offensive finishing closed. | Keep their dispositions. Reopening either requires a distinct hypothesis and contract. Defer weather and new venue adjustments. |

## E2-B. Test the interaction

**First priority is team-score accuracy.** Use one predeclared comparison on identical games. Keep the same fitting method, data, shrinkage and tuning budget in the two challengers.

| Forecast | What it answers |
| --- | --- |
| Frozen Phase D forecast | How well does the existing 50/50 blend predict each team's points? |
| Additive challenger | Do individual rush/pass strengths, defensive allowances and play tendencies improve the score forecast? |
| Interaction challenger | Does matching each offense's tendencies and strengths to the opposing defense's weaknesses add value beyond the additive challenger? |

Estimate both teams' points separately and derive margin and total from the same pair. Use earlier games to estimate tendencies in comparable down, distance and score situations. Never use the target game's actual play mix. Shrink thin samples toward earlier-only priors. Keep standardized team ratings unchanged.

Require a direct paired gain over the additive challenger for a matchup claim. A matched placebo should break the offense–defense pairing in the interaction terms while preserving the additive terms, baseline and availability. A gain over the blend alone cannot identify the source of improvement. If only the additive model helps, report that distinction.

## E2-C. Separate tempo from scoring efficiency

If an approved, hash-pinned historical clock source becomes available, audit clock resets, stoppages, period transitions and overtime. Distinguish neutral-state seconds per play, plays per drive, drive duration and expected possessions. Estimate shared game volume from both teams' earlier tendencies. Check volume forecasts against actual opportunities separately from their effect on points.

Compare otherwise identical forecasts with and without the volume adjustment. Account for volume already reflected in scores or ratings. A fast team should not earn a stronger rating simply by playing more snaps. Missing clock evidence defers this comparison alone.

## E2-D. Test matchup-specific uncertainty

Ask whether explosiveness, consistency or projected volume help explain errors after accounting for completed games and the expected margin. Hold point forecasts fixed when comparing distributions. Use the frozen Phase E simple benchmark and any qualified Phase E alternative on the same rows. Evaluate distribution error, win probability calibration, interval coverage and width. Separate improvements in the mean from improvements in uncertainty.

A changed mean needs its own earlier out-of-fold forecasts, residuals, uncertainty fits and calibration checks. Never attach Phase E's fitted probabilities to a new score forecast. Without sufficient history, keep the existing eligible forecast and record the gap.

## Decision before Phase F

E2-A through E2-D describe questions within **at most one additional registered E2 look**. They do not create four evaluation rounds. Prefer the matchup comparison alone. Include tempo or uncertainty only if separately identifiable, feasible and frozen in that same declaration. Defer unsupported additions without a replacement search.

1. Finish Phase E unchanged. Preserve its evidence and eligible finalists. If the proposed amendment is declined, follow the approved Phase F path.
2. Before spending a look, require a separately approved experiment contract under the [research checkpoints](v6-checkpoints.md). Freeze the primary claim, arms, matched controls, practical thresholds, power estimates, multiplicity, compute budget and stopping rules. Defer when the inputs, earlier folds or power cannot support the primary comparison.
3. Use regular-season 2015–2019 and 2021–2025 only. Fit transforms and coefficients on earlier seasons. Admit weekly evidence only from earlier weeks available by cutoff. Evaluate matched 2022–2025 FBS–FBS games and report FBS–FCS separately. Exclude markets. Record prior exposure and treat results as exploratory.
4. Require the existing score safeguards against V5, direct improvement over the relevant frozen baseline, season and early-week stability, and the registered control checks. Apply the probability gates to any distribution claim. Preserve Amendment 16. If a comparison fails, close or defer it without changing thresholds or rerunning selection.
5. Record advance, close or defer for each question. Only independently qualified candidates may enter the final pool. Retain existing finalists when nothing qualifies. Keep the [Phase F](../plans/2026-12-14/v6-research-completion.md#phase-f-confirm-on-the-2026-holdout) caps, exposure exclusions and separate authorization. No optional branch delays confirmation indefinitely.

## E3. Joint final scores

**Default to the next research cycle.** Phase D supplies expected points and Phase E models the margin. Neither gives the probability of every possible pair of final scores. A joint model could represent shared possession volume and correlated scoring. If both teams tend to score more in the same games, that can widen the range of totals while narrowing the range of margins.

Require a versioned pregame distribution over nonnegative integer home and away scores, normalized with no final ties. Resolve overtime once. Verify that summing over score pairs recovers team expectations, margin and total distributions, and the probability of a home win. Preserve both expected scores for distribution-only comparisons. Check covariance, marginal calibration and joint accuracy against a simple benchmark under the [F5 joint-law requirements](../plans/2026-11-29/f5-predictive-distributions.md#3-consume-an-f3-joint-law-when-available).

Moving E3 ahead of confirmation requires a separate decision on historical feasibility, computational cost and a specific incremental hypothesis. It has no scoring allocation here. Power-rating redevelopment and any future production work have separate approval paths.
