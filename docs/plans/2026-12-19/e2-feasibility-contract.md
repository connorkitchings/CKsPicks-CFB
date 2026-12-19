# E2 feasibility contract (non-scoring)

- **Status:** Draft for owner review; execution not authorized.
- **Date:** 2026-12-19
- **Parent:** [E2 planning review, revision 3](e2-matchup-interaction-review.md) and draft [Amendment 2](../2026-12-14/v6-research-completion.md#amendment-2).
- **Frozen specification:** sections 2–8 of the review (sign convention, arms, ridge, temporal schedule, football measurements, placebo mechanics, decisions) are this contract's frozen specification and are restated by reference without change. In particular: gain = reference loss − challenger loss; `τ_M = 0.5` and `τ_I = 0.25` (provisional); δ = 0.03 (provisional); seed `20260928`; 2020 excluded throughout.

## 1. Scope (non-scoring)

- Build and verify the point-in-time measurements.
- Verify earlier blend residuals: cutoffs, the V5 component, and out-of-fold provenance for 2018, 2019 and 2021.
- Run leakage, 2020-exclusion and temporal tests.
- Check derangement feasibility and matching quality.
- Run **real 2022-fold fits only** (training seasons 2018, 2019 and 2021), producing outcome-free prediction diagnostics.
- Run the synthetic sensitivity study (section 5).

Out of scope: any ledger look, any 2023–2025 real-outcome fit, any 2026 data, any declaration.

## 2. Permitted inputs and boundaries

- **Allowed scores:** final scores for 2015–2019 and 2021 (training targets for the 2022 fold, already exposed).
- **Allowed play data:** 2015–2025 play-level data, only through the cutoff-respecting measurement builder.
- **Allowed exports (allowlist):**
  - team-cutoff profiles;
  - coverage counts;
  - reliability, computed on 2015–2019 and 2021 only;
  - 2022-fold coefficients, and predictions on 2022–2025 rows;
  - prediction-difference distributions (RMS and quantiles of `int − add`, and of each placebo minus `int`).
- **Prohibited:**
  - loading 2022–2025 game outcomes or team-score tables;
  - any join of candidate predictions to headline outcomes;
  - exporting `offense_score` or `defense_score` aggregates, or any per-target-game statistic;
  - profiles computed after a target game's cutoff;
  - in-sample fit statistics for any fold containing headline seasons.
- **Enforcement:** path-level refusal, a guard rejecting metric keys (as in Phase E `verify-history`), and an export-schema allowlist.
- **Leakage tests:** perturbing target-game plays, final scores or any future game must leave every earlier feature and prediction unchanged.

## 3. Freeze before any real fit

Frozen before any real fit: features, play treatments, the expected-pass specification, the shrinkage rules, the ridge policy and its `τ` values, the placebo mechanics, the decision table, and the diagnostic output list. The **practical justification of δ** (section 4) must be approved by the owner first. Diagnostics then lead to pass or fail only. A change needs a dated amendment with its reason, owner approval and disclosure. No iterative feature selection.

## 4. δ justification (owner approval required before any real fit)

Express δ = 0.03 team-score MAE in outcome-free football terms:

- the implied RMS shift of about 0.75–0.94 points per team score;
- the corresponding margin shifts;
- comparison with the retained increments: about 11% of the blend's gain over V5 (0.282), against 0.057 for R1 and 0.067 for the blend over its placebo;
- the complexity cost of three added terms.

A minimum detectable effect is never used as a justification of value. The filled-in section is a deliverable for owner approval.

## 5. Synthetic sensitivity study

Run on the production procedure's code paths, with synthetic outcomes injected through an environment object (the Phase E rehearsal pattern), on the real pregame structure. Synthetic outcomes cover 2018–2025, so training is synthetic too.

- **Scenarios (48):** interaction RMS {0, 0.4, 0.8, 1.5} × additive effect {0, RMS 0.8} × dependence {independent; game shock with home/away ρ = 0.3 plus week shocks; plus team-season persistent effect SD 1.0} × error {Gaussian, Laplace}. Error scale is matched to the recorded blend MAE of 9.303.
- **Datasets:** 1,000 per scenario with no interaction (12 scenarios); 200 for the other 36.
- **Bootstrap:** the full 2,000 block resamples per dataset, plus 20 derangements and all fits per dataset.
- **Monte Carlo uncertainty:** Wilson 95% intervals on every rate (half-widths about 0.014 at 1,000 datasets for p ≈ 0.05; up to 0.069 at 200 datasets for p ≈ 0.5).
- **Reproducibility:** seeds from SHA-256(`20260928`, scenario, replicate); a hashed results stage; a byte-identical rerun of a declared subset.
- **Budget:** a CPU-hour cap declared up front. If exceeded, Laplace non-null scenarios are dropped first, in a predeclared order.
- **Reported separately per scenario:**
  - P(L > 0) for H_int and for H_add;
  - P(g ≥ δ), P(L > δ), P(R < δ);
  - P(`S_int`);
  - P(the complete procedure reaches the top row: `S_int`, Above, `U`);
  - the full disposition distribution;
  - FWER under the joint null, P(`S_int` ∨ `S_add`);
  - P(`S_int`) with no interaction but an additive effect;
  - false positives under persistent team and week effects (block-interval validity);
  - placebo pass rates;
  - interval coverage of the oracle gain, from a large independent synthetic sample;
  - bias of the estimated gain;
  - accuracy of the `f(0)` approximation.
- **Status:** advisory to the look 13 decision, not an automatic gate.

## 6. Acceptance criteria

- Every receipt passes.
- Preflights run twice with byte-identical output.
- Measurement coverage is at least 70% pooled and 50% within each prior-game band (the thresholds approved for the F3 possession preflight).
- The ambiguous-play share is under the declared cap.
- Each interaction input has a split-half reliability lower bound above 0 at checkpoint 4 (seasons before the measurement season).
- The earlier blend residuals are verified.
- Derangements are valid, with matching quality reported.
- The synthetic study is complete within budget.
- The ledger still has 12 looks.

## 7. Stop conditions (stop and report; no substitution)

- Any acceptance failure.
- Any interaction input that fails coverage or reliability, since the joint hypothesis cannot then be tested as declared.
- A leakage or guard violation, with any exposure recorded.
- Non-determinism.
- Unverifiable earlier residuals.

## 8. Validation requirements (tests)

- Leakage from future plays and games.
- 2020 exclusion.
- The expected-pass training schedule for each season.
- The shrinkage expanding rule.
- Derangement constraints and bitwise preservation of the additive inputs.
- The ridge closed form, units and penalties.
- The sign convention.
- The truth table against an independent oracle, including unavailable statistics and Holm with p = 1.
- The integrity dependency map.
- Path refusal and metric-key guards.
- Synthetic determinism.
- `make check`.

## 9. Deliverables

- Receipt stages `e2-feasibility-*-<commit12>`.
- A Results section (to be added at execution) with coverage, reliability, leakage, folds, derangement quality, 2022-fold diagnostics and synthetic tables.
- A session log.
- An owner decision memo for look 13: proceed to an execution contract, revise, or defer.

## 10. Not authorized by this contract

Look 13, an E2 execution contract, Phase F, 2026 data, Production changes, or a push. Approval of this draft authorizes only the work in sections 1–9, and only after the owner approves it.
