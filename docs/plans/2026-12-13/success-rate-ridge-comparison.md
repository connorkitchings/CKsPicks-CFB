# V6 Increment 4: success rate on the scores-only ridge

- **Status:** Implemented
- **Created:** 2026-12-13
- **Planner:** Sol
- **Approval source:** The owner approved this exact path on 2026-12-13, including δ = 0.05 team-score points. The approval covers the ridge experiment only. The owner accepts that the result will likely be labelled exploratory and that the one look may end inconclusive, and directed that the implementation session score in the same session if every preflight check passes. Record: `session_logs/2026-12-13/10-v6-ridge-approval.md`.
- **Implementation log:** `session_logs/2026-12-13/11-v6-success-rate-ridge.md`. Planning: `session_logs/2026-12-13/09-v6-increment4-planning.md`.
- **Commit policy:** Separate planning commit. Terra commits code, receipts, a dated declaration and then Results on local `dev`.

## Goal and acceptance

**Question.** Does one linear success-rate correction to the frozen scores-only ridge improve FBS-vs-FBS team-score forecasts on 2022–2025?

[Increment 3](../2026-12-02/repeatable-signals-brief.md#results) nominated one measurement, offensive success rate (held-out partial R² +0.039, largest at checkpoint 4). A nomination authorizes one controlled game-level comparison. It is not adoption. [Roadmap](../../planning/v6-roadmap.md) · [Research protocol](../2026-11-12/02-offseason-research-protocol.md) · [Checkpoints](../../planning/v6-checkpoints.md)

**Done when** one reproducible decision (advance, close or inconclusive) is recorded in Results, from one registered look, with the roadmap, exposure table and plan index updated.

### Arms

| Arm | Forecast | Fit |
| --- | --- | --- |
| **R0** | [Increment 2's ridge](../2026-12-02/simple-benchmarks.md), unchanged: alpha 10, offseason retention 0.50, `scripts/research/simple_benchmark_models.py` | Weekly refit, byte-identical to Increment 2 |
| **R1** | R0 team points + β·z for each team row | R0 as above; one β per scored season, fit on earlier seasons only |
| **Control** | R0 + β·z with observed z values shuffled | Same as R1 |

- **z** is the team's own season-to-date adjusted offensive success rate, standardized with the mean and standard deviation of the observed training rows.
- There is no intercept, no interaction, no clipping and no second-stage change to R0.
- **Missing values:** a row with no success-rate value uses R0 unchanged and is left out of the β fit and the standardization. Each such row is counted by cause: `no_eligible_game` (no available earlier FBS-vs-FBS game), `zero_denominator` (zero valid plays) or `fcs_team`.

### Fitting β

For each scored season S in 2022–2025, fit OLS of (actual team points − R0) on z. Training rows are FBS-vs-FBS team rows from 2018, 2019, 2021 and the seasons of 2022–2025 before S. R0 values come from Increment 2's pinned prediction files.

### What a result means

- **Advance:** this correction is a cheap F2 candidate for Increment 5 selection. It is not adoption.
- **Close:** retires only this linear correction on this ridge baseline. It does not settle whether success rate helps a different team-strength model (F1/F2 solver arms) or a possession-based forecast (F3).
- **Inconclusive:** advancement is deferred. Another look needs a dated amendment declared first.

### Primary metric and decision

The sole primary metric is FBS-vs-FBS **team-score MAE gain**, the mean of |e_R0| − |e_R1| over team rows. Positive means R1 is better.

The interval is a paired season/week block bootstrap: 2,000 replicates, seed `20260928`, the same indices for every arm. **Both team rows of a game always resample together**, because season/week blocks keep them in one block.

**Threshold (approved 2026-12-13): δ = 0.05 team-score points.** This is the minimum gain for keeping this cheap arm in Increment 5, about 0.5% of the ridge's 9.458 MAE on 2022–2025. The owner approved δ on that basis.

| Decision | Rule |
| --- | --- |
| Advance | gain ≥ δ and block 95% lower bound > 0 |
| Close | block 95% upper bound < δ |
| Inconclusive | anything else |

### Power, frozen before scoring

- **Planning proxy:** the season/week block SE of the R0-versus-V5 team-score difference on 2022–2025, from Increment 2's headline `metrics.json` (`a27b2585…`). The implied minimum detectable effect (MDE) is 2.8 × SE.
- This is a planning proxy. It is not claimed to be conservative, because the variability of R1 − R0 is unmeasured.
- From the published interval (+0.128, block 95% −0.002 to +0.246) the proxy SE is roughly 0.063 and the MDE roughly 0.18. Preflight reads the exact SE. δ is expected to fall below this MDE, so the result is expected to be designated **exploratory** under the protocol's power-disclosure rule (`protocol.yaml` `power_disclosure`, [Amendment 12](../2026-11-12/02-offseason-research-protocol.md)). The designation does not change the decision rules.
- Results report the realized R1 − R0 SE.

## Baseline and constraints

Inspected: local `dev` at `a21ad321`. Both gates that held V6 have passed: the final regular-season close (`session_logs/2026-12-13/01-final-close.md`, [status](../../status.md)) and [EPA Production verification](../2026-12-09/cfbfastr-epa-adoption.md#production-activation-results).

### Population and exposure

- **Scored:** one look on 2022–2025, 2,998 FBS-vs-FBS games, 5,996 team rows.
- **β training only:** 2018, 2019 and 2021. They are never scored here.
- **FBS-vs-FCS** games (485 on 2022–2025) are reported separately. The FBS team's row gets the correction; the FCS team's row is `fcs_team`.
- **Excluded:** 2020, postseason, markets, V5 ratings and priors as inputs. No 2026 row enters candidate fitting or scoring.
- **Exposure:** 2022–2025 were already examined by V5 replays, the baseline audit, Increment 1 (ledger look 2) and Increment 2 (look 4). 2018, 2019 and 2021 nominated the measurement. This is not independent confirmation.

### Pinned inputs

Local mirror `CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6`. Verify each SHA-256 before opening a file.

| Input | Pin |
| --- | --- |
| R0 predictions and comparators, 2018/2019/2021 | `ratings-lab/v1/runs/simple-benchmarks-early-ee58a69bd768/predictions.parquet`, `549723d1…` |
| R0 predictions and comparators, 2022–2025 | `ratings-lab/v1/runs/simple-benchmarks-headline-7db2931302ce/predictions.parquet`, `82313a93…` |
| Feature frame, postseason exclusions, crosswalk, neutral-site table, Silver summary and rebuild root | The pins in the [Increment 3 contract](../2026-12-02/repeatable-signals-brief.md#pinned-inputs) |
| V5 and frozen P3 comparators | The pins in the [Increment 2 contract](../2026-12-02/simple-benchmarks.md#comparator-forecasts-and-receipts) |
| Silver `byplay`, 2015–2019 and 2021 | Increment 3 mirror stage `repeatable-signals-silver-mirror-94018b597e0f7bd2` (`b4713213…`) |
| Silver `byplay`, 2022–2025 | New read-only Preview mirror (preflight receipt 1) |
| Increment 3 rows (parity reference) | `ratings-lab/v1/runs/repeatable-signals-3f8e8fcfe615/rows.parquet`, verified through its `scoring.json` (`1840a888…`) |

### Measurement carried forward from Increment 3

- Success thresholds 0.50 / 0.70 / 1.00 of needed yards on downs 1 / 2 / 3–4, the goal-to-go rule, and `yards_to_first` as the distance.
- `scrimmage_play_mask`, and the "zero valid plays" missing rule.
- Opponent adjustment **once**, through `adjust_team_game_values`, from that season's usable FBS-vs-FBS games at the cutoff (kickoff + 6 h).
- The runner imports `repeatable_signals.team_game_values` and `window_inputs`. It never edits `scripts/research/repeatable_signals.py` (SHA-256 `6cccd7bf…`).

### Weekly assembly

This is new code with explicit tests.

- Inputs are built for **every forecast week**, including opening weeks with no eligible history. The cutoff is the earliest regular-season kickoff of the season and week.
- An empty window produces missing values without calling `window_inputs`.
- Increment 3's loaders stop at 2021, so the runner loads 2022–2025 itself. `unit_values` expects `home_conference` and `away_conference` columns, which this measurement does not use.
- **Parity** uses Increment 3's original checkpoint rule, unchanged (`repeatable_signals.checkpoint_rows`, `scripts/research/repeatable_signals.py:554`): checkpoint k is the first weekly cutoff with at least k available FBS-vs-FBS games, provided at least 3 later games are scheduled. At those rows, for 2015–2021, the weekly assembly must reproduce Increment 3's `rows.parquet` exactly: offense success-rate keys, counts, values, and missing rows with their causes.

### Limitations accepted by design

- One slope applies to every week. A value from one game enters with the same β as a value from ten. The band diagnostics show where this matters.
- z standardizes values from different weeks together, so early-season values, which are noisier, have the widest spread.

## Ordered changes

**Terra write set:** `scripts/research/success_rate_ridge.py`, `tests/ratings_lab/test_success_rate_ridge.py` and `conf/research/offseason_2027/success_rate_ridge.json`, plus the post-scoring documents below. Nothing under `src/`, `web/`, `contracts/` or `scripts/pipeline/`.

### 1. Runner, weekly assembly and tests

Fixtures required:

- empty history (a week with no prior game) and a one-game history
- zero valid plays
- a prior-week game whose kickoff + 6 h falls after the cutoff, which is excluded
- a later play that leaves every earlier input bit-identical
- β fit on earlier seasons only
- missing values fall back to R0, counted by cause
- the season guard refuses 2020 and 2026
- the negative control keeps missing rows missing
- a second scoring look for the same declaration is refused, and the report-only command registers none

### 2. Preflight receipts (no candidate scored)

1. A read-only Preview mirror of Silver `byplay` for 2022–2025, checked against the Silver summary content SHAs and written create-once.
2. Weekly-assembly parity with Increment 3, as above.
3. R0 replay parity ≤ 1e-9 against the early file `549723d1…` and the headline file `82313a93…`; V5 and P3 comparator hashes verified.
4. Input coverage and missing causes by season, prior-game band and population.
5. Input and code hashes, and the power disclosure with the exact proxy SE and MDE.

Then a dated **declaration commit** with `conf/research/offseason_2027/success_rate_ridge.json`, pinning the inputs, the module SHA-256s, δ, the seeds and the preflight stage.

### 3. One registered scoring look

- Ledger family `v6_success_rate_ridge`, protocol `offseason_2027_v1`. The look requires a clean tree.
- The runner reads the actual ledger position from the verified chain and records it. Look 6 is only the expectation.
- **Recoverable.** The run writes create-once, immutable outputs, each with its SHA-256 in the stage manifest: the R0, R1 and control predictions, the fitted β per fold, and the metrics.
- If reporting or documentation fails, work resumes from those saved outputs through a report-only command, which registers no new look. A second scoring look for the same declaration is refused.

### Predicted locus (diagnostic only)

The pooled team-score result alone decides. Increment 3's checkpoint 4 (the first cutoff with at least 4 available games and at least 3 later games scheduled) is **not** the same set as a forecast slice of rows whose team has exactly 4 prior eligible games. Their membership can differ.

Report as game-level diagnostics: the exactly-four slice, the 4–5 band, and bands 0–1, 2–3, 6–7 and 8+. A prior eligible game is an available FBS-vs-FBS game of that team at the cutoff.

**Predicted pattern:** gains are largest around 2–5 games and fade by 8+.

### Also reported

- Team-score signed bias (forecast − actual) by home/away role for R0, R1 and V5.
- Total MAE (R1 against R0 and V5) and margin MAE (R1 against R0, V5 and P3), as diagnostics only.
- Results by season and band, β per fold, and game-level and team-clustered sensitivity intervals.
- FBS-vs-FCS results.
- **Total-error cancellation, per game.** With signed team errors e_home and e_away:
  - the share of games where the two have opposite signs
  - the cancellation amount |e_home| + |e_away| − |e_home + e_away|, for R0 and R1
  - the change in total error split into the change in summed absolute team error minus the change in cancellation

  Average bias by role is not used for this question.

### Negative control

Shuffle observed z values only, among eligible FBS teams at the same (season, week) cutoff, with teams taken in name order. Rows with missing values stay missing, which preserves missingness. Seed: `default_rng([20261213, season, week])`. Refit β on the permuted training rows and score against real outcomes. **If the control meets the advance rule, interpretation pauses for diagnosis** from the saved outputs.

### 4. Post-scoring checkpoint

Terra owns it, following the [checkpoint template](../../planning/v6-checkpoints.md):

- fill in Results below
- update the roadmap's Increment 4 row with the decision and the next authorized action
- add the exposure-table row
- update the [plan index](../index.md)

## Validation

- Focused tests in `tests/ratings_lab/test_success_rate_ridge.py`, then `make check`, `git diff --check` and `uv run mkdocs build --strict`.
- Deterministic rerun of preflight yields identical hashes.
- **Stop gates:**
  - Any parity failure: no look is registered. Record it in preflight and diagnose.
  - If reuse needs an edit to `repeatable_signals.py`, return to Sol.
  - A material change to arms, metric, threshold, population or control returns to Sol before execution.

## Handoff/amendments

- **Approval gate:** passed; the owner approved this exact path, including δ = 0.05, on 2026-12-13. Next, a fresh Terra session implements it with the repository's implement-plan skill.
- **Independent work:** the [holdout export amendment](../2026-11-12/05-holdout-replay-readiness.md) and the [F3 preflight](possession-team-score-preflight.md) have their own approvals and do not gate this contract.
- **Prerequisite note:** this experiment scores certified final points. It does not wait on the historical overtime quarantines, which affect regulation-score and play-level uses only.
- **Amendments:** none.

## Preflight results

Run 2026-12-13 from a clean tree at `4a61a290`, before any candidate forecast. All receipts passed. A second preflight run produced the identical stage SHA-256.

| Receipt | Result |
| --- | --- |
| 1. Silver `byplay` mirror, 2022–2025 | Four partitions match their content SHAs. Stage `success-rate-ridge-silver-mirror-13dabb0193ec9da0` (`94cf6730…`) |
| 2. Weekly-assembly parity, 2015–2019 and 2021 | Exact on 3,080 checkpoint rows: keys, counts, values and causes. 0 missing rows |
| 3. R0 replay | Maximum absolute difference 0.0 on 2,542 early and 3,483 headline games. V5 and P3 hashes verified |
| 4. Coverage | The only causes are `no_eligible_game` and `fcs_team`; no `zero_denominator`. On 2022–2025 FBS-vs-FBS, 554 of 5,996 team rows are `no_eligible_game`, all in the 0–1 prior-game band |
| 5. Hashes and power | Proxy SE 0.062883 (n = 2,998), MDE 0.176172. δ = 0.05 is below the MDE, so the result is **exploratory** |

Preflight stage: `success-rate-ridge-preflight-4a61a29011b3` (`deae72d2…`). Declaration: `conf/research/offseason_2027/success_rate_ridge.json`, which pins the four modules, every input, δ, the seeds and that stage.

Also checked, inputs only: season-to-date success rates on 2022–2025 (season means 0.415–0.424) are in line with 2015–2021 (0.412–0.425).

## Results

**Decision: advance** (2026-12-13), labelled **exploratory**. The success-rate correction goes to Increment 5 selection as a cheap F2 candidate. It is not adopted.

One registered look: family `v6_success_rate_ridge`, **ledger look 6**, declaration commit `ff40b1ab`, run `success-rate-ridge-ff40b1ab17d0`. The report-only command reproduced all four output hashes and added no look.

| Saved output | SHA-256 |
| --- | --- |
| `team_rows.parquet` (R0, R1, control and V5) | `a2d1cdeb…` |
| `betas.parquet` | `a4f7a09f…` |
| `metrics.json` | `554e12a2…` |
| `scoring.json` | `3df007e5…` |

### Primary result

2,998 FBS-vs-FBS games, 5,996 team rows. Positive gain favors R1.

| Arm | Team-score MAE | Gain over R0 | Block 95% | Rule |
| --- | --- | --- | --- | --- |
| R0 | 9.4575 | | | |
| R1 | 9.4007 | **+0.0568** | +0.016 to +0.097 | advance |
| Control | 9.4603 | −0.0027 | −0.006 to +0.001 | close |

- **The margin over the threshold is small.** The gain is 0.007 above δ = 0.05, and the interval reaches down to +0.016, well below δ.
- Game-level (+0.016 to +0.098) and team-clustered (+0.012 to +0.102) intervals agree on sign.
- Realized block SE 0.0202, against the planning proxy 0.063. The exploratory designation was fixed before scoring and stands.
- The control does not meet the advance rule, so interpretation does not pause.

### Where the gain appears

| Season | Gain | β (points per SD of z) |
| --- | --- | --- |
| 2022 | +0.120 | 1.71 |
| 2023 | +0.074 | 1.70 |
| 2024 | −0.001 | 1.69 |
| 2025 | +0.036 | 1.51 |

The pooled result rests mostly on 2022 and 2023. **2024 and 2025 are each below δ.** These season slices carry no intervals.

| Prior eligible games | 0–1 | 2–3 | 4–5 | exactly 4 | 6–7 | 8+ |
| --- | --- | --- | --- | --- | --- | --- |
| Gain | +0.051 | +0.093 | +0.039 | +0.016 | +0.019 | +0.073 |

**The predicted pattern did not appear.** Gains were expected to be largest around 2–5 games and to fade by 8+. The 2–3 band is largest, but 8+ is second and the exactly-four slice is small. These are diagnostics and do not change the decision.

### Other diagnostics

| Target (FBS-vs-FBS) | R1 compared with | Gain | Block 95% |
| --- | --- | --- | --- |
| Team score | V5 (R0 alone: +0.128) | +0.185 | +0.042 to +0.316 |
| Margin | R0 | +0.226 | +0.147 to +0.310 |
| Margin | V5 | +0.051 | −0.188 to +0.276 |
| Margin | P3 | −0.356 | −0.677 to −0.090 |
| Total | R0 | −0.088 | −0.189 to +0.012 |
| Total | V5 | +0.563 | +0.342 to +0.779 |

- **Totals got slightly worse while team scores and margins improved.** R1 lowers the summed absolute team error by 0.114 per game, but it also lowers the cancellation between opposite-signed errors by 0.202, so total error rises by 0.088. The share of games with opposite-signed errors falls from 51.6% to 50.0%.
- **Signed bias by role** barely moves: R0 home +0.48 and away −0.66; R1 +0.53 and −0.66; V5 +1.49 and +0.28.
- **FBS-vs-FCS** (485 games): FBS-team rows gain +0.116; FCS rows are unchanged by design.

### What this settles

The correction cleared the declared rule on 2022–2025, seasons already examined by four earlier experiments. It is not independent confirmation, and it says nothing about success rate inside an F1/F2 solver or an F3 possession forecast. **Next:** carry R1 into Increment 5 selection under its own contract, where the fading season pattern and the small margin over δ should be weighed.
