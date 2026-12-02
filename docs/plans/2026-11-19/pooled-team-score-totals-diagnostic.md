# Pooled team-score totals diagnostic

- **Status:** Approved for isolated historical execution, 2026-12-02. Results pending.
- **Created:** 2026-11-19
- **Planner:** Sol
- **Approval source:** On 2026-12-02 the owner approved starting historical research immediately and implementing the [V6 roadmap](../../planning/v6-roadmap.md) with this experiment first. This amends the November 19 timing for this contract. The 2026 holdout follows its separate export and confirmation contracts.
- **Implementation log:** none yet. Drafted in `session_logs/2026-11-19/01-v6-methodology-research.md`.
- **Commit policy:** Local research changes on `dev`; no push without owner instruction.

## Why this exists, and what it does not repeat

The [V6 methodology survey](../../research/v6-methodology-survey-2026-11.md) proposed a team-score formulation for totals. Two earlier results bound what is still untested, and this contract is limited to the remainder:

- **Step 4C (run 2026-11-15)** tested shrinkage (ridge alpha 1 to 1000) and two linear feature forms of the **same four ratings** (F1: one combined offense-minus-defense feature; F2: offense sum and defense sum) in a single **total-regression** head. No form gained more than 0.02 total MAE against a declared 0.20; the predictions' correlation with actual totals is +0.13 to +0.18, only 0.07 to 0.09 MAE better than a constant. 4C concluded the flat total is a signal limit, not an over-shrinking or cancellation defect. **This contract does not re-run shrinkage or the sum forms.**
- **Step 4D (run 2026-11-15)** tested the stored neutral-site flag on the **margin** head (neutral-site bias overshot from -1.50 to +2.53 on 80 FBS-vs-FBS games; low power). **This contract does not re-test a neutral-site flag.**
- The [totals drive-sample declaration](../../modeling/offseason_totals_drive_sample.md) builds new upstream inputs (scoring-opportunity creation, finishing, starting field position). That is the rating-state input path. This contract uses **no new inputs**.

**December 2 amendment.** S1 is the additive control. Its home and away role terms cancel when summed, leaving the sum of offensive ratings and the sum of defensive ratings, the same predictor form as Step 4C F2. F2 minimizes game-total error and S1 minimizes team-point error. Report their observed difference. S2, the multiplicative model, is the sole totals challenger.

## Experiment declaration

| Field | Content |
|---|---|
| Question | Does a pooled symmetric team-score model, `team_pts ~ own_off + opp_def + role`, provide a useful control, and does its multiplicative log-link form carry more game-total signal from the existing Operational V5 rating states than the baseline four-term total bridge? |
| Changes | Total head only. Rows are team-games (two per game). **S1 (additive):** identity link, features own offense, opponent defense and a role term (+1 home team, -1 away team, so one coefficient set serves both roles). **S2 (multiplicative):** log link on the same features, penalized with the equivalent of the baseline's alpha 10. Predicted total = predicted home points + predicted away points in both arms. No neutral-site flag (it exists locally for 2021 to 2025 only, and 4D found no effect). |
| Frozen | Ratings and rating states, offsets, the margin head and its predictions, interval construction and calibration, earlier-only fitting, the regular-season corpus (postseason removed), and the pre-declared population definition. |
| Refitted | The total head only, earlier-only for each validation season (fitted on strictly earlier seasons, same recipe as the baseline bridge), per arm. The baseline total predictions are rebuilt from the serving states and must reproduce the stored Operational V5 totals within the absolute tolerance in Preflight before candidate scoring. A training-mean total is reported as a sanity check. |
| Population | Regular-season FBS-vs-FBS (headline), FBS-vs-FCS reported separately. First evaluation window 2018, 2019 and 2021 (pooled); 2022 to 2025 reported once. 2026 is **not** scored (holdout rule; scored once after the final close under the protocol). |
| Cannot show | That no better total exists (the ratings may simply not carry it); anything about margin; anything about new inputs (opportunity creation, finishing, field position, weather); a clean out-of-sample result (2022 to 2025 are examined seasons, not independent confirmation); any 2027 behavior. |

The target is each team’s verified final points including overtime. A verified final score remains eligible when the plays omit an overtime period. The earlier evaluation window was chosen after one- and two-season fits in 2016 and 2017 destabilized earlier candidates.

## Preflight

Use the Step 4C baseline logic from the pinned `c4.py`, `b5.py` and `b4.py` sources. Their SHA-256 values and the original `step4c_totals_results.json` location are in the [script table and Step 4C results](../2026-11-14/01-v5-baseline-audit-and-analysis-framework.md#step-4c-results-totals-head-declared-and-run-2026-11-15-owner-approved-plan). Exclude candidate paths and the `p4.py` and `b6.py` scripts, which expose 2026. Verify hashes and inspect Parquet season metadata before reading rows. Check seasons again immediately after each load and before filtering. Reject any 2026 row. Load only the historical inputs needed by the baseline.

Check exact one-to-one game-key equality, total and population counts, and finite unrounded predictions. With matching SHA-256s, the pass criterion is maximum absolute difference ≤ `1e-9` points with zero relative tolerance. Record that maximum and whether it equals zero. The audit observed 0.0 in Step 4C and 2.8e-14 in a separate offline repair reproduction. A discrepancy suspends candidate scoring pending diagnosis. A baseline-only receipt consumes no candidate look.

## Implementation and validation

1. **Pin inputs.** Use the environment-selected offline research mirror. Verify the feature frame, intended-update rating states, postseason exclusions, season-specific classification and independent benchmark against the receipts in `conf/research/offseason_2027/p3_reference.json` or the implemented [foundation contract](../2026-11-29/v6-research-foundation.md). Record the hashes used. Restrict reads and fitting to 2015–2019 and 2021–2025 regular-season games. Reject duplicate keys, missing states or unknown classifications before fitting.
2. **Reproduce the comparator.** Use the existing Operational V5 bridge recipe, including its train-fold standardization and pinned offsets. Rebuild each validation season from strictly earlier seasons. Compare every stored 2022–2025 total by game key using the Preflight criterion. Expect 3,483 games, including 2,998 FBS-vs-FBS. Earlier selection folds have no corresponding stored total benchmark and use the same verified replay recipe. Stop on a key, count or parity discrepancy.
3. **Fit the two declared arms.** Use exactly two rows per game, one per offense. Derive the home and away point offsets as half the total offset plus or minus half the home-margin offset, respectively. Use the same train-fold feature scaling for both arms. Predict team points as its offset plus a fitted signal. S1 uses a linear signal and S2 uses the exponential of the linear signal. Fit both by minimizing the sum of squared team-point errors plus ten times the sum of squared coefficients, with a free intercept. This preserves the alpha-10 penalty and handles shutouts directly. Sum the two point predictions before rounding. Use the frozen V5 margin for every official margin output.
4. **Check the experiment before scoring.** Check the S1 role terms sum to zero. Test game-to-team row pairing, home/away sign and offset reconstruction, and a shutout fixture for S2. Verify earlier-only fits, including scaling and the training-mean comparator. Assert that both role rows stay in the same fold, totals equal the sum of team scores, and every candidate covers the identical game keys. Abort on missing inputs, nonfinite predictions or failed convergence. Store outputs under a new lab run identity.
5. **Register the look.** Pin the script hash, commit, protocol hash, input hashes and forecast cutoff lineage. Declare the expected gain on FBS-vs-FBS total MAE, paired error-difference SD and minimum detectable gain under the [research protocol](../2026-11-12/02-offseason-research-protocol.md) before the scoring run. Record selection and headline evaluations in the shared ledger and use common resample indices across arms.
6. **Evaluate S2.** Apply the registered decision rule to S2 on both windows. Report S1 as a control on identical games. Use two-sided 95% paired season/week block intervals and the game-level and team-clustered totals sensitivities in the protocol.

## Results

Candidate scoring is pending. Follow the [V6 checkpoint](../../planning/v6-checkpoints.md) when recording the result.

Report game counts, total MAE, gain versus Operational V5, predicted-total standard deviation, and correlation with observed totals. Include the training-average total as a sanity check. Report each window pooled and by season, with FBS-vs-FCS in separate tables. On the same games report team-score MAE and mean signed error (predicted minus actual), pooled and split by home/away role. For comparison, derive V5 team means from its frozen total and home margin. Team-score errors are descriptive and carry no additional adoption threshold.

| Result for S2 on FBS-vs-FBS | Next decision |
|---|---|
| Total MAE gain of at least 0.20 points on both windows and the lower endpoint of each paired interval above zero | Carry the score formulation into the simple-benchmark comparison. |
| Gain below 0.05 points on both windows and predicted-total correlation within 0.03 of V5 on each | Close this score-equation experiment. Prioritize possession, opportunity and scoring-efficiency inputs. |
| Any other result | Record an inconclusive finding and continue benchmark and signal work. Predeclare any follow-up before reusing the examined seasons. |

Record the full result, run identity, pinned evidence and checks in this Results section. Put the contract result link in ledger metadata and the decision with its downstream action on the roadmap. Model adoption follows the existing protocol. Record a material design amendment before spending another look.
