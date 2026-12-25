# V6 evidence checkpoints

> **Current ordering (2026-12-25):** V6 work follows workstream W2 of the [project roadmap](project-roadmap.md): methodology planning and an outcome-blind audit come first. This page does not set the next action.


> **Status (2026-12-21):** The E2 sections are stale: "Proposed matchup checkpoint" still reads "If E2 is approved", but E2 was approved, executed as look 13 on 2026-12-20 and closed with an additive-only result and no interaction claim. See the [project roadmap](project-roadmap.md) and the [Phase F readiness review](../plans/2026-12-21/v6-phase-f-readiness-review.md).

Use this page when drafting an increment and when interpreting a run. The contract records approval, the frozen design, and its full result. The shared experiment ledger records each scoring look. The [roadmap](v6-roadmap.md) records which decisions follow.

| When | Enter in the contract | Action |
| --- | --- | --- |
| **Before scoring** | State the football question, target, arms, comparator, population, cutoff, eligible seasons, observed windows and earlier exposures. Pin code, inputs, and protocol. Declare the primary metric, variability, minimum detectable gain, expected location of an effect, and decision rules. Identify which later increments depend on the answer. | Check contract approval and prerequisite receipts. Record baseline reproduction under **Preflight**. An unresolved prerequisite blocks its consumers. Register a scoring look when the experiment evaluates candidates. |
| **After scoring** | In **Results**, record run identity and immutable evidence links, key and coverage checks, matched counts, effect size with paired uncertainty, and season/population slices. State whether a gain appeared where predicted. Classify the evidence under the declared rules, including null or inconclusive results. | Link each ledger look to the contract's Results section through its metadata. Add the actual windows and type of exposure to the roadmap. A failed integrity check routes to diagnosis before interpreting performance. |
| **Roadmap review** | In **Results**, record the reasoning for advancing, closing, deferring, or amending the hypothesis. Identify the downstream brief that changes and independent work that can continue. | Update the roadmap row with the decision, contract Results link, and next authorized action. Preserve the original declaration and record a dated amendment before any new evaluation with changed inputs, hypotheses, or rules. |

The roadmap exposure table and experiment ledger serve different readers. The table explains which periods informed design or evaluation, including historical looks and overlap between increments. The ledger identifies the individual scored runs and their frozen inputs. A forecast-only replay has a preflight receipt and spends zero candidate-scoring looks.

## Link every experiment to the model specification

From 2026-12-14, every experiment contract states, before scoring:

1. which finished capability of the [V6 model specification](v6-model-specification.md) it informs: power ratings, team profiles, game projections, or probabilities and uncertainty;
2. which component it changes: strength estimation, measurements, scoring translation, context, style or scoring environment, blending, or distributions;
3. what evidence would justify retaining that change;
4. whether it affects independent ratings, game forecasting, or both;
5. which later research decision depends on its result.

A change that affects the ratings is also judged against the specification's rating scorecard. Lower rating movement is not treated as better in itself.

## Worked checkpoint for Phase E predictive distributions

Look 12 shows how to read a result where the controls also pass the gate. The finalist B cleared every V5 gate, but so did the shuffled-input controls `B_perm` and `D_perm`, so the V5 gates measure the improved mean rather than the probability model. The decision therefore rests on the incremental rules: B beat the constant-scale baseline A (lower bound 0.0030, Holm-adjusted p 0.016) by a margin just under its minimum detectable effect, and D did not resolve its shape claim (Holm-adjusted p 0.075). Record both facts, keep `parent_adoption_status: blocked_by_amendment_16`, and link the [results](../plans/2026-12-18/phase-e-predictive-distributions.md#look-12-results).

## Proposed matchup checkpoint

If [E2](v6-matchup-and-game-environment.md) is approved, record these decisions before the final freeze.

| Question | Evidence and stop rule |
| --- | --- |
| Can the input be reconstructed before kickoff? | Verify hashes, season coverage, small-sample rules and future-data perturbation. Missing clock evidence defers tempo. |
| Does the pairing help? | Compare with both the frozen blend and an additive model on identical rows. Preserve additive inputs in the pairing placebo. Without a direct gain, make no interaction claim. |
| Is the effect counted once? | Trace opponent adjustment, possession volume and uncertainty through the baseline and challenger. Resolve overlap before scoring. |
| Can the result advance? | Require the applicable frozen safeguards, historical folds and direct incremental evidence. A changed mean needs fresh calibration. Record limitations and preserve existing finalists when no challenger qualifies. |

## Worked checkpoint for the pooled team-score experiment

| Observation | Decision and consequence |
| --- | --- |
| A pinned hash, exact game-key check, finite-value check, count, or numerical parity check fails | **Defer** candidate scoring. Record the failed check in Preflight and trace the input or recipe discrepancy. Benchmark and measurement briefs can proceed. |
| S2 meets the contract's material-gain rule | **Advance** the multiplicative team-score equation to comparison with the simple benchmark. Record its team-score errors and which games contributed to the totals improvement. |
| S2 meets the null rule | **Close** this totals formulation on the current ratings. Continue the simple benchmarks and the measurement work on scoring efficiency and opportunities. |
| S2 yields an inconclusive result | **Defer** advancement. Document uncertainty or variation across windows. An **amend** decision requires a concrete revised question and a dated declaration before another look. |

S1 is the additive team-score control. Its comparison with the earlier total regression helps explain the fit. The S2 thresholds and the complete candidate result belong in the [first contract](../plans/2026-11-19/pooled-team-score-totals-diagnostic.md).
