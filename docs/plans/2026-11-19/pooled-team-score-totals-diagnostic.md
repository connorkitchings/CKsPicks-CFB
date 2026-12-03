# Pooled team-score totals diagnostic

- **Status:** Approved for isolated historical execution, 2026-12-02. Results pending.
- **Created:** 2026-11-19
- **Planner:** Sol
- **Approval source:** On 2026-12-02 the owner approved starting historical research immediately and implementing the [V6 roadmap](../../planning/v6-roadmap.md) with this experiment first. This amends the November 19 timing for this contract. The 2026 holdout follows its separate export and confirmation contracts.
- **Implementation log:** `session_logs/2026-12-03/01-v6-increment1-scoring.md`. Drafted in `session_logs/2026-11-19/01-v6-methodology-research.md`.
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

### Declaration, December 3, 2026 (before any candidate fit)

Recorded before S1 or S2 was fitted on any real game. Nothing below changes the Experiment declaration above. It fills in the "Before scoring" row of the [V6 checkpoint](../../planning/v6-checkpoints.md).

- **Primary metric.** FBS-vs-FBS total MAE gain of S2 over Operational V5, `mean(|V5 total error| − |S2 total error|)`, so a positive value means S2 is better. Reported per window: the selection window (2018, 2019 and 2021, pooled) and the headline window (2022–2025). S1 and the training-mean total are controls on the same games and use the same bootstrap resample indices (2,000 season/week block replicates, seed `20260928`).
- **Variability and minimum detectable gain (proxy-based).** No S2 fit exists before scoring, so the paired difference is approximated by `|V5 total error| − |training-mean total error|` on the 2,199 selection-window FBS-vs-FBS games. Its mean is −0.192 points: V5 beats the training mean by 0.19.
  - Game-level SD of the paired differences: **1.913** points.
  - Season/week block-bootstrap SE of the mean (`block_index_matrix` + `block_bootstrap`): **0.0333** points.
  - Minimum detectable gain at 80% power with a two-sided 5% test (`mde`): **0.093** points at the selection n of 2,199, and **0.080** points projected to the 2,998 headline FBS-vs-FBS games.
  - The 0.20-point advance threshold is **above** both MDEs, so either window can detect a gain of that size. This is a proxy. The real S2-versus-V5 differences may be more or less variable than the training-mean differences.
- **Expected location of an effect (testable football prediction).** If the multiplicative form helps, it should help most in high-scoring matchups. In those games two strong offenses compound in a log-link model, while the additive bridge adds them up. Declared slice: games whose V5 forecast total is above the 75th percentile of that fold's V5 fitted totals on its training-season FBS-vs-FBS games (pregame, refitted per fold on training seasons only). Report the paired S2 and S1 gains inside and outside the slice. **The slice is descriptive and is not part of the decision.**
- **Decision rules (S2, FBS-vs-FBS).**
  - **Advance:** gain ≥ 0.20 points **and** the lower end of the paired 95% season/week block interval above zero, on **both** windows.
  - **Close:** gain < 0.05 points **and** S2's predicted-total correlation with actual totals within 0.03 of V5's, both holding on **both** windows.
  - **Inconclusive:** anything else.
- **Consequence of a win.** A qualifying S2 only advances to comparison with the increment 2 simple benchmark. This experiment makes no adoption claim. Adoption needs the full protocol's family-level comparison and negative control (`conf/research/offseason_2027/protocol.yaml`).
- **S1 versus Step 4C F2.** Required by the December 2 amendment, no F2 rerun: S1 FBS-vs-FBS total MAE is compared with the published F2 values, 13.907 (selection) and 13.507 (headline). This shows what fitting team points instead of totals changed. S2 stays the only challenger.
- **Pins.**
  - Protocol `offseason_2027_v1`. `protocol.yaml` SHA-256 `47678b7d83ff52ed5afe9c1cbe96287475dca5eebf7e185bb277aa1ec6c88785`, last changed in commit `9526138b`.
  - Runner: `scripts/research/pooled_team_score_totals.py`.
  - Baseline loader: `scripts/research/verify_v5_total_replay.py`, SHA-256 `0f0a375e0cf4169512c8bdd6be1435a56d5a740bea0f12b972c24668d3a28ef3`.
  - Inputs: as in the Preflight table.
  - The commit that holds this declaration and the tested runner is the one each ledger look pins. Its SHA and the runner's SHA-256 are recorded in Results.
  - `score` refuses to run from a working tree with uncommitted changes.
- **Looks.** Exactly two candidate looks: `score --window selection`, then `score --window headline`. Each runs once from the pinned commit. The headline look first checks V5 total **and margin** parity against the stored forecasts (≤ `1e-9`) and registers no look if parity fails. Results are verified from the saved outputs, never by re-running the command.

The target is each team’s verified final points including overtime. A verified final score remains eligible when the plays omit an overtime period. The earlier evaluation window was chosen after one- and two-season fits in 2016 and 2017 destabilized earlier candidates.

## Preflight

Use the Step 4C baseline logic from the pinned `c4.py`, `b5.py` and `b4.py` sources. Their SHA-256 values and the original `step4c_totals_results.json` location are in the [script table and Step 4C results](../2026-11-14/01-v5-baseline-audit-and-analysis-framework.md#step-4c-results-totals-head-declared-and-run-2026-11-15-owner-approved-plan). Exclude candidate paths and the `p4.py` and `b6.py` scripts, which expose 2026. Verify hashes and inspect Parquet season metadata before reading rows. Check seasons again immediately after each load and before filtering. Reject any 2026 row. Load only the historical inputs needed by the baseline.

Check exact one-to-one game-key equality, total and population counts, and finite unrounded predictions. With matching SHA-256s, the pass criterion is maximum absolute difference ≤ `1e-9` points with zero relative tolerance. Record that maximum and whether it equals zero. The audit observed 0.0 in Step 4C and 2.8e-14 in a separate offline repair reproduction. A discrepancy suspends candidate scoring pending diagnosis. A baseline-only receipt consumes no candidate look.

### Receipt, December 2, 2026: passed

Forecast-only parity of the stored Operational V5 totals. No candidate was fitted or scored, so no candidate look was consumed.

- **Command:** `CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6 uv run python -m scripts.research.verify_v5_total_replay`, exit code 0. It read only the pinned local research mirror, not R2 or the data lake.
- **Code:** run on top of documentation commit `6f13e635`, with the runner committed alongside this receipt. Runner SHA-256 `7f5e63ec3aade8d8cd6036da9e76706db77b7bbde184c0f2e47026e0f8b15f96`. Replay reference manifest SHA-256 `d2d0a4d7bfa20f19450e1eabd713172bda0f75de3fb908e11835ced9e393f89f`.
- **Result:** maximum absolute difference **0.0** points, exactly zero, against the `1e-9` tolerance. 3,483 matched one-to-one game keys in 2022–2025, including 2,998 FBS-vs-FBS. The fitting frame had 8,520 regular-season games after the postseason exclusion, with seasons 2015, 2016, 2017, 2018, 2019, 2021, 2022, 2023, 2024, 2025.
- **Environment:** Python 3.12.12; numpy 2.2.6, pandas 2.3.1, pyarrow 26.0.0, scipy 1.16.1, scikit-learn 1.7.2.
- **Runner fix before the passing run:** the first attempt stopped with a `TypeError` while applying the postseason exclusion, because `MultiIndex.isin` received a `map` object. Hash checks and the season guards had already passed, and no comparison had run. The fix passes the same keys as a list. It relaxes no check.
- **Loader refactor, December 3, 2026:** the frame-building step moved into `load_baseline_frame`, which now also projects team points and the margin offset and checks that team points sum to the stored total and margin. Re-run with the same command: maximum absolute difference **0.0** (exactly zero), 3,483 keys, 2,998 FBS-vs-FBS. New runner SHA-256 `0f0a375e0cf4169512c8bdd6be1435a56d5a740bea0f12b972c24668d3a28ef3`.

| Verified input or recipe | SHA-256 |
| --- | --- |
| `source/rebuild/6a/6a-rebuild-w5-20261007-r2/forecast/feature_frame.parquet` | `7cdfcfeb4e3748124ff13d722f70f072f1968020b34f59aea83134958c6beffd` |
| `source/artifacts/research/data-first-football-v1/forecasts/intended-update/runs/v5-intended-update-corrected-w5-r1/historical-states.parquet` | `8df690ce3d35ece3ae0bf9f68d7c6953e5907a8a7ef63f8e36fc35aa279ddaec` |
| `output/operational-v5-historical-2026-11-14/postseason_game_ids.json` | `99f1c2a70f9d0a79013bc08e8dcff891455b23bedc9d668d8be26620cdcb41b8` |
| `source/cfbd-2026-11-15/teams_2015.json` | `947359f00946ae40ebbacd75ce91e94eb676455bf0f596f4e398f665199990bf` |
| `source/cfbd-2026-11-15/teams_2016.json` | `3650be057492a4e1e6721acb410e4a4639964f68327eebdf19e4c72c846de9d1` |
| `source/cfbd-2026-11-15/teams_2017.json` | `803696fa0c78ecaaa1abced7f20e56af3f4a6a70104f6e274f2ba557f1fb42cf` |
| `source/cfbd-2026-11-15/teams_2018.json` | `23f7c74f369d1e63fdb43dbe7b2f14e71b4438524f67bd0f43aeb8f03ba064a7` |
| `source/cfbd-2026-11-15/teams_2019.json` | `719b72a5af0202b2ac93015c790a4f2e5b246cf52e6f89af963845ada55a160d` |
| `source/cfbd-2026-11-15/teams_2021.json` | `c7a9c031fa99cbb296232c577b6dbfe21ae80a2c363ea97609528e59e320f720` |
| `source/cfbd-2026-11-15/teams_2022.json` | `2272d7f19c38bf307478dda134e4621244e4a27ba382c22fc4dedcc379bd7439` |
| `source/cfbd-2026-11-15/teams_2023.json` | `7c5f1debf95de5fe7468c1aa0221bbe20b617ec83277bb66fd0a310884863571` |
| `source/cfbd-2026-11-15/teams_2024.json` | `889c37ab96b71c99240e113fbeff9c7b01436591059a2abcadf6d464b14598b0` |
| `source/cfbd-2026-11-15/teams_2025.json` | `78d129eb285cc28a449dd6ea0bed158198998960b7186e78436ad3c2573114ba` |
| `output/regular-season-benchmark-2026-11-15/predictions_operational_v5.parquet` | `5651b023a440838b0901863f7629a8ffc913945f9b1768ecb23ce12e82370da2` |
| `scripts/step4-2026-11-15/c4.py` | `42231e6364c849a39d6bdc0af74e902d379ff6804d9f333c975561be077279ba` |
| `scripts/step4-2026-11-15/b5.py` | `7fbd116886081794fa48e7dc95667525439c003986c4684bff706aee4900dde9` |
| `scripts/step4-2026-11-15/b4.py` | `17f0dca4c5e747cba664fbe4132350dfa56f83388fb3e7fd3f1ac004f4f79d98` |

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
