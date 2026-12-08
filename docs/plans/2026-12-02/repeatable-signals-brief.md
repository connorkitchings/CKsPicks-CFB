# Repeatable scoring signals

- **Status:** Scored 2026-12-08 (ledger look 5): success rate (offense) nominated, four pairs closed, nine deferred; see [Results](#results). Scoring approved 2026-12-08. Preparation was authorized December 2. The runner was built and tested on December 8, and the single look was scored the same day from the declaration commit. The three design decisions were settled by the owner on December 3 (see Owner design decisions). Scoring approved 2026-12-08: the owner confirmed the implementation interpretations and lifted the V6 pause for local research on December 8, with every push held until the verified December 13 final close.
- **Implementation log:** The runner `scripts/research/repeatable_signals.py` and its synthetic tests were built December 8 on a local branch, under the owner's plan to build ahead of the close while holding scoring and every push (`session_logs/2026-12-08/01-v6-increment3-runner-build.md`). Preflight receipts 1–5 passed and the power proxy is declared (see Preflight results). The pinned config `conf/research/offseason_2027/repeatable_signals.json` is prepared. The owner confirmed the interpretations below on December 8 without changes, so the runner, the preflight and the pinned config stand. Contract preparation: `session_logs/2026-12-03/03-v6-increment3-contract.md`.
- **Decision this settles:** which team-level measurements carry enough repeatable, incremental information about future scoring to justify one controlled game-forecast comparison in Increment 4. Nothing here is adopted. [Roadmap](../../planning/v6-roadmap.md) · [Research protocol](../2026-11-12/02-offseason-research-protocol.md) · [Research program, Phase 2](../../planning/v6-research-program.md)
- **Supersedes:** Stage A of the [adjusted-YPP diagnostic](../2026-11-19/adjusted-ypp-predictive-diagnostic.md). Its question is the adjusted-YPP row below and is answered by this contract's single look. It registers no look of its own.

## Question

At a point-in-time forecast cutoff, does a team unit's season-to-date measurement predict that unit's later opponent-adjusted points per possession beyond season-to-date opponent-adjusted points per possession, and is it stable enough to trust? The screen is evidence rungs E1 (reliability) and E2 (out-of-sample incremental validity). It cannot show game-level MAE gains, causation or market value. Those need Increment 4's registered game-forecast comparison.

## Seasons and exposure

| Season | Role | Why |
| --- | --- | --- |
| 2015 | Training rows only; no held-out result | No earlier season exists to fit on. |
| 2016, 2017 | Training rows for later seasons; held-out results **descriptive only** | Each held-out fit sees one or two earlier seasons. Protocol Amendment 10 lets a season select among candidates only if its fit saw at least three earlier training seasons, so these results never count toward nominating, deferring or closing a measurement. |
| 2018, 2019, 2021 | **Nomination seasons**: held-out results decide | Fits see 2015–2017, 2015–2018 and 2015–2019 respectively. |
| 2020 | Excluded | Never exists in any input. |
| 2022–2025 | **Not read** | Reserved for Increment 4's game-forecast comparisons. The runner filters every source to seasons ≤ 2021 before decoding rows; no 2022–2025 play, drive, score or target enters the screen. |
| 2026 | Not read | Holdout. |

**Prior exposure of the nomination seasons**, disclosed with every result:
- **Game-level evaluations:** 2018, 2019 and 2021 were the evaluation window of Increment 1 (ledger look 1, pooled team-score totals) and of Increment 2 (ledger look 3, simple benchmarks).
- **Pace:** the November baseline audit (step 3C) correlated earlier possession counts with final totals on 2016–2019 and 2021.
- **Measurement families:** Closed V6's four- and five-factor measurement stages evaluated related measurement families at the game level ([baseline audit](../2026-11-14/01-v5-baseline-audit-and-analysis-framework.md)).
- **Without exposure:** the November 19 drive sample carried no outcomes, and the adjusted-YPP Stage A was never run.

This screen uses a different unit and target (team-unit rows, rest-of-season adjusted efficiency), but the same games. Its results are therefore not independent of those findings.

## Pinned inputs

The local research mirror is `CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6`. Verify each file's SHA-256 before opening it, and check Parquet season metadata before reading rows.

| Input | Source and pin | Use |
| --- | --- | --- |
| Forecast frame | `source/rebuild/6a/6a-rebuild-w5-20261007-r2/forecast/feature_frame.parquet`, `7cdfcfeb…` | Game keys, team names, `kickoff_utc` and nominal weeks only. No rating or outcome columns. |
| Postseason exclusions | `output/operational-v5-historical-2026-11-14/postseason_game_ids.json`, `99f1c2a7…` | Regular season only. |
| Classification crosswalk | Stage `28b3be0320d512ca` (`499369b8…`), `game_population.parquet` (`6ec3c3ec…`) | FBS-vs-FBS headline population and team IDs. |
| Season team lists | `source/cfbd-2026-11-15/teams_<season>.json`, pinned in `conf/research/offseason_2027/p3_reference.json` | Conference membership for the conference-season sensitivity clusters. |
| Neutral-site table | Increment 2 stage `simple-benchmarks-neutral-site-773ee2b62d74694a` (`0c926e5f…`) | Venue sign for the adjuster. Every 2015–2021 key is verified, with 0 unknown. |
| Rebuild root and Silver summary | `source/rebuild/6a/6a-rebuild-w5-20261007-r2/root-manifest.json` `7865d35336b039f8983ee235c6855d2795a9b35233a779a7a67a959aee89d9b0`; `.../silver/summary.json` `06aa324f7092b6b3660947dc234d15d20f3436c7103a198877c24da5ea1cef75` | Name the exact Silver `byplay` (`byplay_v1`) and `drives` (`drives_v1`) partition per season by content SHA. |
| Silver `byplay` and `drives`, 2015–2019 and 2021 | Preview lake, read-only, content SHA verified by `lake.read_dataset`; mirrored in preflight (receipt 1) | Play and drive evidence for every measurement. Not mirrored locally today: the local mirror holds `byplay` only for 2021–2026 under `output/score-attribution/`, and its 2021 file hash differs from the pinned partition. |
| November drive sample audit | `.worktrees/model-head-start-evidence/totals/output/drive_audit.parquet` `4cf742b34130c823271ab9c63962c1411f9d0f44b2ee319fed35620c085bdb00` and `inputs.json` `c87e1ed34d0c1a541c8826dd428a96c20ad1a4d6139bbe3143b999e806b6c965` (git-ignored worktree; copied into the mirror under its hash in preflight) | Parity reference for the rebuilt drive ledger, read with a `season <= 2021` row filter. |

Inputs exclude markets, V5 ratings and priors, CFBD postgame win probability and Elo, and every 2022–2026 row.

## Point-in-time construction

**Rows.** One row per FBS team, unit (offense or defense), season and checkpoint. Checkpoint *k* ∈ {2, 4, 6, 8} is the first weekly cutoff at which the team has at least *k* usable FBS-vs-FBS games. A row exists only if the team has at least 3 later FBS-vs-FBS games with a usable target value. A schedule-only count shows 123–130 eligible team-seasons per season at each checkpoint: about 1,550 rows per unit in the nomination seasons and 3,100 in total.

**Cutoff and eligible input games.** These reuse Increment 2's rule.
- **Cutoff:** the earliest regular-season kickoff in that season and week.
- **Eligible input game:** from an earlier week of the same season, with assumed availability (kickoff + 6 hours) at or before the cutoff (`reanchoring.filter_cutoff_games`).
- **Contribution:** every usable game at the cutoff enters the adjuster's league-wide history. The row's own input comes from its team's usable games.

**Target games.** The team's FBS-vs-FBS games from the cutoff week onward. Input games come from earlier weeks and target games from the cutoff week or later, so they are disjoint by construction. An earlier-week game not yet available at the cutoff enters neither side. A synthetic test asserts that changing any target-game play leaves every input value bit-identical, and that changing any input-game play leaves the row's target unchanged.

**Plays, drives and points.** All of these reuse the V5 definitions.
- **Plays:** `data.play_filters.scrimmage_play_mask`, the V5 eligible filter minus kicking plays. It excludes garbage time, penalties and overtime.
- **Drives:** `ratings.possession_measurements.build_possession_ledger`. A drive is eligible if it is `possession_eligible`, in regulation and has no `quality_reason`.
- **Points:** eligible attributed offensive points from the same ledger's scoring events.

**Opponent adjustment happens once, at the measurement layer.** Every measurement, including the incumbent and the target, uses `charts.adjusted_epa.adjust_team_game_values`:
1. A single weighted venue coefficient is fit on the offense rows. Venue sign is +1 home, −1 away and 0 at a verified neutral site.
2. The values are venue-neutralized.
3. V5's unchanged 4-pass `adjust_possession_history` opponent-adjusts them.

The adjuster takes team-game `(numerator, denominator)` pairs.
- **Inputs:** adjusted at each cutoff from the usable FBS-vs-FBS games of that season only.
- **Targets:** each target game's raw value is venue-neutralized and offset by its opponent's adjusted level, from a season-end fit on all of that season's FBS-vs-FBS games **except the focal team's**. The focal team's input games therefore never inform its target, not even through the opponent adjustment.
- **No double adjustment:** the screening regression adds no opponent or schedule terms.
- **Residual dependence (disclosed):** games between third parties can inform both the input-side and target-side opponent levels. They enter the incumbent and every challenger identically.

**Incumbent and target.**
- **Incumbent:** season-to-date adjusted points per possession.
- **Target:** rest-of-season adjusted points per possession, the possession-weighted mean of the adjusted target-game values.
- **Points per possession** = eligible offensive points ÷ eligible possessions. A game is unusable for this measure if its scoring attribution is unresolved or it has zero eligible possessions (the V5 `ppp` rule). An unusable game is dropped from that team-unit's sums. It does not make the cumulative value missing.

## Measurements

Each measurement is screened separately for offense and defense; the defensive value is the same quantity allowed. **Coverage needed** is the matched held-out headline rows as a share of rows with a usable incumbent.

| Measurement | Source fields | Numerator ÷ denominator per team-game | Missing when | Status |
| --- | --- | --- | --- | --- |
| Adjusted yards per play | `byplay.yards_gained` | Yards on scrimmage plays ÷ scrimmage plays (sacks included as pass plays) | Zero scrimmage plays | **Screened** (answers adjusted-YPP Stage A) |
| EPA per play | `byplay.ppa` | Sum of `ppa` ÷ scrimmage plays | Any scrimmage play in the game has missing or non-finite `ppa` (the V5 `epa_per_possession` rule); the game is dropped | **Screened.** Caveat: `ppa` comes from CFBD's expected-points model, whose training window is not documented. It is a function of play state, not team outcomes, but it is not provably point-in-time. |
| Success rate | `byplay.down`, `yards_to_first`, `yards_to_goal`, `yards_gained` | Successful scrimmage plays ÷ scrimmage plays with valid down and distance. Success means gaining at least 50% / 70% / 100% of the needed yards on downs 1 / 2 / 3–4 (`ratings_lab.measurements` thresholds, with `yards_to_first` as distance) | Zero valid plays | **Screened** |
| Opportunity creation | `byplay.down`, `yards_to_goal`; ledger drive eligibility | Eligible regulation drives with an eligible first-down play strictly inside the opponent's 40 ÷ eligible regulation drives (drive-sample definition) | Zero eligible drives; a drive with undeterminable status is dropped | **Screened** |
| Finishing | Ledger scoring events | Eligible attributed points on opportunity drives ÷ opportunities | Zero opportunities, or unresolved attribution or failed score reconciliation in that game (only that game is dropped; owner decision 1) | **Screened**, coverage-limited at checkpoint 2 |
| Starting field position | `byplay.yards_to_goal` on each eligible drive's first play | Mean yards to goal per eligible drive | No drive with a known start | **Context only.** Reported beside opportunity creation and finishing, never nominated, as the earlier brief specified. |
| Interceptions per dropback | `byplay.dropback`, `interception_turnover` | Interceptions ÷ dropbacks on scrimmage plays | Zero dropbacks | **Screened** (offense giveaway; defense takeaway) |
| Fumbles lost per scrimmage play | `byplay.fumble_turnover` | Fumbles lost ÷ scrimmage plays | Zero plays | **Screened** |
| Clock tempo (seconds per play) | None pinned | — | — | **Not supported** (see below) |

**Measurements the pinned inputs cannot support.**
- **Clock tempo.** Pinned Silver `byplay` has no clock column. A December 3 read-only schema check of the pinned 2015 Silver `drives` partition found only drive plays, yards, periods, field position, opportunity flags, points and turnovers: no clock fields. Silver `plays`, where clock fields survive, is not pinned in the rebuild's Silver summary. Seconds per play and time of possession are deferred until a suitable historical clock source is pinned (owner decision 2). Possession counts are supported, but the earlier brief ruled out recomputing the audit's possession-count findings, so no pace arm substitutes.
- **Fumble-recovery luck.** `byplay` records only fumbles lost (`fumble_turnover`), not total fumbles, so the classic recovery-rate luck component cannot be built. The turnover row is limited to the two rates above. Any turnover-luck arm Increment 4 drafts must come from these observed rates.
- **FBS-vs-FCS rest-of-season screen.** Only 7 to 19 FBS-vs-FCS games per season fall after week 4, so a rest-of-season FCS target barely exists. The FBS-vs-FCS population is reported as coverage counts only, with no comparisons. FBS-vs-FCS games never enter the headline adjuster.

## Frozen comparison

The same procedure applies to every measurement × unit (14 screened pairs: 7 measurements × 2 units).

| Element | Frozen choice |
| --- | --- |
| Incumbent | Season-to-date adjusted points per possession, same unit |
| Future target | Rest-of-season adjusted points per possession, same unit (offense scored, or defense allowed) |
| Matched population | FBS team-unit rows at checkpoints 2/4/6/8 with a usable incumbent, a usable challenger and a target from at least 3 usable later FBS-vs-FBS games. Rows missing the challenger leave **both** arms for that comparison and are counted by cause: zero denominator, unresolved attribution, missing `ppa`, or insufficient later games. A missing value is never treated as poor performance. |
| Model | For each held-out season *S*, ordinary least squares of target on checkpoint indicators plus the incumbent (incumbent arm), and plus the challenger (challenger arm), fit on rows from strictly earlier screening seasons. Standardization uses training rows only. No imputation, interactions or tuning. |
| Incremental predictive metric (E2) | Held-out partial R² = 1 − Σ SSE(challenger arm) / Σ SSE(incumbent arm), pooled over the nomination seasons. Also reported by season, by checkpoint and descriptively for 2016–2017. |
| Stability statistic (E1) | Split-half reliability at checkpoint 8 (and 4, descriptive). Odd- and even-numbered usable input games give two raw, venue-neutral season-to-date values per team-unit. Their correlation across team-seasons is Spearman–Brown corrected. It is computed for every measurement and for the incumbent, on input games only, so it never touches targets. |
| Uncertainty, primary | Cluster bootstrap over **team-seasons**, 2,000 replicates, seed `20260928`. Held-out predictions are fixed and rows are resampled by cluster. One shared index matrix per unit and matched key set is used for both arms. Team-season clusters keep every checkpoint row of a team-season together, which accounts for rest-of-season targets that share games across a team's repeated checkpoint rows. |
| Uncertainty, sensitivity | Cluster bootstrap over **conference-season** clusters, with independent FBS teams as their own cluster. This captures most cross-team target overlap, because most later games are conference games. Also reported: game-free season contrasts, meaning the partial R² sign in each nomination season. |
| Multiplicity | Holm correction across the 14 screened pairs, on one-sided cluster-bootstrap p-values (share of replicates with partial R² ≤ 0). |
| Coverage needed | Matched rows ≥ 70% of incumbent-eligible rows in the pooled nomination seasons, and ≥ 50% at every checkpoint. Otherwise the pair is coverage-limited. |
| Power disclosure | Declared after preflight and before the look, with no challenger fitted. The proxy is the incumbent arm against a checkpoint-indicators-only arm on the nomination seasons. Report its partial R², the team-season cluster SE and the implied minimum detectable partial R² (2.8 × SE). |

## Decision rules

For each measurement × unit, using only the nomination seasons:

Close takes precedence over nominate: when the close condition holds, the measurement is closed even if its gain is statistically positive. For example, a primary interval of 0.002 to 0.008 meets the positive-effect conditions but rules out the minimum useful gain, so it closes.

- **Nominate for Increment 4** if the close condition does not hold and all of the following hold:
  - coverage is met
  - the Holm-adjusted primary one-sided p < 0.05, with the primary 95% lower bound above zero
  - the conference-season sensitivity 95% lower bound is above zero
  - partial R² is positive in at least 2 of the 3 nomination seasons
  - the split-half reliability 95% lower bound at checkpoint 8 is above zero
  - the family's negative control passes (below)
- **Close** if coverage is met and the primary 95% upper bound of partial R² is below δ = 0.01, the minimum useful partial R² (owner decision 3). Closing means the measurement adds less than a 1% reduction in held-out squared error over adjusted points per possession at the stated confidence, whether or not that smaller gain is statistically positive.
- **Defer for insufficient evidence** in every other case, that is, neither closed nor nominated: coverage-limited, an interval spanning both zero and δ, a failed sensitivity or season-sign condition, or unestablished reliability. The record states which condition failed.

Each measurement is decided per unit. A measurement is nominated for the units that qualify. Opportunity creation and finishing are reported jointly (incumbent + creation + finishing, descriptive) to show whether a gain comes from creating or converting opportunities. The 2016–2017 held-out results and all stability statistics outside the nomination seasons are reported but never move a decision.

## Negative controls

- **One control per measurement × unit.** The challenger's season-to-date values are permuted across team-units **within the same season, checkpoint and unit**, with `numpy.random.default_rng([20261204, season, checkpoint, unit_code])`. The incumbent and target stay real. The control runs through the identical fit, bootstrap and decision rule.
- **Why within season and checkpoint:** this keeps the schedule composition and checkpoint timing that a coarser shuffle would let a control exploit, which is the lesson of Increment 2's integrity amendment. It breaks only the link between a team's measurement and its own future scoring.
- **Integrity rule:** if any control meets the nomination rule, the family has an integrity failure. Interpretation pauses for diagnosis from saved outputs before any result is read. The look stays recorded either way.
- **Reported:** how many of the 14 controls clear each condition.

## Ledger and looks

- **One look in total.** Family `v6_repeatable_signals`, protocol `offseason_2027_v1`. The look number is assigned from the verified chain at execution (expected 5).
- **Entry:** arm `measurement_screen`, control arm `within_season_checkpoint_permutation`. Metadata carries the measurement list, the module and input SHA-256s and the contract Results link. It is written before any challenger statistic is computed.
- **One run:** a single run computes every measurement, both units, all held-out seasons and all controls, from a pinned clean commit. Re-runs are refused. Any further look needs a dated amendment declared before it.
- **The adjusted-YPP diagnostic spends no look.** Its Stage A is the adjusted-YPP row of this look, and its Stage B is replaced by the Increment 4 path below.
- **Preflight is forecast-free** (receipts 1–5). The power proxy fits no challenger.

## Preflight receipts (after approval, before the look)

1. **Silver mirror.** Read-only Preview lake reads of `byplay` and `drives` for 2015–2019 and 2021, verified against the Silver summary's content SHAs, written create-once to the local mirror with a receipt. The reader refuses any season after 2021.
2. **Ledger parity.** The rebuilt possession and scoring ledgers reproduce the November drive audit's eligible-drive and scoring-event counts for 2015–2019 and 2021, per season. The audit copy is SHA-checked and read with a season filter.
3. **Adjuster parity.** The existing `adjusted_epa_window` byte-identity test passes at the pinned commit, and the adjuster reproduces a hand-checked synthetic case.
4. **Rows and coverage, inputs only.** Rows per season × checkpoint × unit, and usable-input coverage per measurement with missing causes, including finishing coverage under both missingness rules (owner decision 1). These are computed before any target is read. The included-versus-excluded final-score comparison is reported with Results.
5. **Input and code hashes.** Every input above, the neutral stage and the runner module (`scripts/research/repeatable_signals.py`).

Then come the power proxy and a dated declaration commit with the pinned config, then the single look.

## Preflight results (December 8, 2026)

Runner commit `e33afbc0`, module SHA-256 `6cccd7bf…` (full value in the pinned config). No challenger was fitted and no ledger entry was written.

1. **Silver mirror.** Stage `repeatable-signals-silver-mirror-94018b597e0f7bd2` (`b4713213…`). For each of 2015–2019 and 2021, the `byplay_v1` and `drives_v1` partitions were read from the Preview lake, verified against the Silver summary's content SHAs and written create-once to `source/silver-mirror/`.
2. **Ledger parity.** The rebuilt ledger matches the November drive audit exactly in every season: eligible drives, known-status drives, opportunities, opportunities with known points, drive starts, scoring drives and points. The audit was read with `season <= 2021`.

   | Season | Eligible drives | Opportunities | Scoring drives | Points |
   | --- | ---: | ---: | ---: | ---: |
   | 2015 | 19,886 | 8,208 | 6,715 | 39,838 |
   | 2016 | 19,667 | 8,177 | 6,724 | 40,281 |
   | 2017 | 19,690 | 8,148 | 6,609 | 39,395 |
   | 2018 | 19,867 | 8,314 | 6,826 | 41,100 |
   | 2019 | 19,443 | 8,251 | 6,870 | 40,950 |
   | 2021 | 19,041 | 8,169 | 5,804 | 34,371 |

3. **Adjuster parity.** The `adjusted_epa_window` golden test passes (maximum gap 0.0), and the hand-checked two-team case recovers a venue coefficient of 0.5.
4. **Rows and coverage, inputs only.** Each unit has 3,080 rows (offense) or 3,078 to 3,080 (defense, by measurement), of which 1,548 are in the nomination seasons: 123–130 team-seasons per season and checkpoint. Usable-input coverage is at least 99.8% for every measurement and unit at every checkpoint.
   - **Missing inputs:** EPA per play is missing for 1 defense row and 2 offense rows (`ppa`). The incumbent is missing for 2 defense rows (unresolved attribution).
   - **Finishing under owner decision 1:** 3,074 offense rows and 3,075 defense rows usable. Missing: 5 and 2 rows from failed reconciliation, 1 offense row from unresolved attribution, 1 defense row with zero opportunities.
   - **Finishing under the November cumulative rule:** 2,673 offense rows and 2,675 defense rows, about 87%.
   - **FBS-vs-FCS games:** 98–117 per season, reported as counts only.
5. **Input and code hashes.** Stage `repeatable-signals-preflight-e33afbc09588` (`640f068e…`) holds every input SHA-256, the neutral stage (`0c926e5f…`) and the module SHA-256.

**Power disclosure** (declared before the look; the incumbent arm against checkpoint indicators only, nomination seasons; no challenger fitted):

| Unit | Rows | Proxy partial R² | Team-season cluster SE | Minimum detectable partial R² (2.8 × SE) |
| --- | ---: | ---: | ---: | ---: |
| Offense | 1,515 | 0.383 | 0.036 | 0.102 |
| Defense | 1,514 | 0.376 | 0.032 | 0.089 |

By season, the proxy ranges from 0.27 (2021) to 0.45 (2019). The SE belongs to the incumbent's large effect; a challenger's increment over the incumbent should have a much smaller SE, so these minimum detectable values are conservative. The run printed NumPy `matmul` RuntimeWarnings; NumPy 2.2.6 with Apple Accelerate raises the same warnings on a clean random product, and every proxy value is finite.

## What Increment 4 receives for each nominated measurement

- the frozen definition, missingness rule and adjuster, with the runner SHA-256, so Increment 4 builds 2022–2025 inputs itself from frozen code
- the nominated units and the screen's evidence: partial R² with primary and sensitivity intervals, per-season and per-checkpoint values, reliability, coverage by checkpoint and missing causes, and the negative-control outcome
- a **predicted locus**: the checkpoints where the held-out partial R² was largest, which Increment 4 must declare as the expected location of any game-level gain
- the exposure disclosure above

A nomination authorizes one controlled game-level comparison. It is not adoption.

## Implementation interpretations (confirmed by the owner, December 8, 2026)

The runner resolves these points where the contract text is not exact. None changes a decision rule. The owner confirmed all eight as written on December 8; the declaration commit freezes them.

1. **Outcome columns for reconciliation only.** The forecast-frame pin says no outcome columns, but owner decision 1 drops games that fail score reconciliation, and its exclusion check needs final scores. The runner reads `outcome_valid`, `home_points` and `away_points` only for the November sample's reconciliation and for the exclusion check. They never enter a measurement or target.
2. **Season filter on single-row-group files.** The forecast frame, crosswalk, neutral table and drive audit each store 2015–2025 in one Parquet row group. The `season <= 2021` filter removes later rows before any frame is built, but pyarrow still decodes that row group to evaluate it. A surviving 2020 or 2022+ row raises.
3. **Checkpoint counting.** "Usable" games for checkpoint *k* are FBS-vs-FBS games available at the cutoff, the schedule-only count, not games usable for a given measure. A row needs at least 3 later scheduled games; one with fewer than 3 usable target games is counted as `insufficient_later_games`.
4. **Target opponent offset.** Target-game value = venue-neutral PPP − (opponent's adjusted level − role center), with the center the possession-weighted mean of adjusted values in the fit that excludes the focal team.
5. **Ledger parity counts.** The drive audit has no event rows, so receipt 2 compares per-season sums of eligible drives, known-status drives, opportunities, opportunities with known points, drive starts, scoring drives and total points.
6. **Negative-control condition.** "The family's negative control passes" is read family-wide: no control among the 14 meets the nomination rule. Controls get their own Holm correction among the 14 controls only, separate from the screened pairs (owner confirmation).
7. **Success thresholds.** `ratings_lab.measurements` exposes no threshold constants, so the runner repeats 0.50 / 0.70 / 1.00 and its goal-to-go rule, with `yards_to_first` as distance.
8. **Interceptions per dropback** counts interceptions on dropback plays only. Silver `drives` is mirrored and hash-checked but no measurement reads its fields; drive measures come from the ledger and `byplay`, as defined above.

## Owner design decisions (December 3, 2026)

The owner settled these before any measurement was built or scored. They settle the design. The owner approved scoring on December 8, when the V6 pause was lifted for local research (pushes stay held until the verified December 13 final close), and the integrity checks (negative controls, the integrity rule and the preflight receipts) stay in force.

1. **Finishing missingness: drop only the affected game.**
   - **Rule:** a game with unresolved scoring attribution or failed score reconciliation is dropped from that team-unit's finishing sums; the team's other usable games stay. One unresolved scoring event does not erase a team's usable history. This matches how the V5 `ppp` rule already treats the incumbent and target.
   - **Comparison rule, reported:** finishing coverage under both rules, this one and the November drive sample's cumulative rule (a unit's rate becomes missing once any input game has unresolved attribution).
   - **Exclusion check, reported:** a descriptive comparison of final-score distributions (team points and game totals) for included and excluded games, by season, so readers can judge whether attribution failures concentrate in high-scoring games. This check informs interpretation only; it does not change any decision rule.
2. **Clock tempo: deferred.** The pinned inputs lack clock fields, and the earlier possession-count audit answers a different question. Clock tempo returns only when a suitable historical clock source is pinned, under a dated amendment before any look that uses it.
3. **Minimum useful partial R²: δ = 0.01.** With adequate coverage, a measurement closes when the primary 95% upper bound of its held-out partial R² is below 0.01, a 1% reduction in held-out squared error relative to adjusted points per possession. Close takes precedence over nominate (see Decision rules).

## Results

Scored December 8, 2026, in one run from the declaration commit `3f8e8fcf` (runner SHA-256 `6cccd7bf…`, unchanged from preflight).

- **Ledger:** look 5 of protocol `offseason_2027_v1`, family `v6_repeatable_signals`, run `repeatable-signals-3f8e8fcfe615`. The entry is `ratings-lab/v1/ledger/offseason_2027_v1/000005.json` (`83dfdeaf…`), and its commit equals the declaration commit.
- **Outputs:** under `ratings-lab/v1/runs/repeatable-signals-3f8e8fcfe615/` in the local lab root: `rows.parquet`, `predictions.parquet`, `metrics.json` (`efa0198a…`) and the stage `scoring.json` (`1840a888…`).
- **Numerical warnings:** NumPy raised `matmul` divide-by-zero, overflow and invalid-value RuntimeWarnings, 340 of each. This is the Apple Accelerate behavior recorded at preflight. Every one of the 40,396 prediction rows and every metric is finite.

**Integrity first.** The negative controls were read before any result. No control meets the nomination rule, so there is no integrity failure. Controls clearing each condition, out of 14:

| Condition | Controls clearing |
| --- | ---: |
| Coverage | 14 |
| Holm-adjusted p < 0.05 (controls corrected among themselves) | 0 |
| Primary 95% lower bound > 0 | 0 |
| Conference-season sensitivity lower bound > 0 | 0 |
| Positive in at least 2 of 3 nomination seasons | 8 |
| Split-half reliability lower bound > 0 | 11 |

Reliability is computed from the real input games, which the permutation does not touch, so controls clear it by construction. Eight of 14 positive in two of three seasons is what chance gives when each season's sign is a near coin flip.

**Decisions.** The table below covers the nomination seasons 2018, 2019 and 2021. Partial R² is held-out and pooled. Intervals are 95% cluster bootstraps: primary over 390 team-season clusters, sensitivity over 49 conference-season clusters. Reliability is split-half at checkpoint 8, Spearman–Brown corrected.

| Measurement × unit | Matched rows | Partial R² | Primary 95% | Sensitivity 95% | Holm p | Season signs 2018 / 2019 / 2021 | Reliability (95%) | Decision | Failed conditions |
| --- | ---: | ---: | --- | --- | ---: | --- | --- | --- | --- |
| **Success rate, offense** | 1,515 | **+0.039** | +0.020 to +0.057 | +0.023 to +0.055 | < 0.01 (0 of 2,000 replicates ≤ 0) | +0.032 / +0.032 / +0.053 | 0.68 (0.61–0.74) | **Nominate** | none |
| Success rate, defense | 1,514 | +0.033 | +0.006 to +0.057 | +0.006 to +0.059 | 0.084 | +0.043 / −0.010 / +0.065 | 0.62 (0.53–0.69) | Defer | Holm p |
| EPA per play, offense | 1,513 | +0.014 | +0.002 to +0.025 | +0.001 to +0.025 | 0.18 | +0.020 / +0.006 / +0.016 | 0.60 (0.50–0.68) | Defer | Holm p |
| Finishing, offense | 1,510 | +0.013 | +0.002 to +0.023 | +0.002 to +0.024 | 0.11 | +0.017 / +0.001 / +0.022 | 0.39 (0.27–0.50) | Defer | Holm p |
| Adjusted YPP, offense | 1,515 | +0.026 | −0.010 to +0.060 | −0.010 to +0.060 | 0.66 | +0.064 / +0.021 / −0.007 | 0.66 (0.56–0.73) | Defer | Holm p, both lower bounds |
| Adjusted YPP, defense | 1,514 | +0.020 | −0.003 to +0.045 | −0.006 to +0.046 | 0.47 | +0.015 / +0.010 / +0.034 | 0.62 (0.52–0.69) | Defer | Holm p, both lower bounds |
| Opportunity creation, offense | 1,515 | +0.009 | −0.003 to +0.019 | −0.002 to +0.018 | 0.63 | +0.002 / +0.011 / +0.013 | 0.41 (0.29–0.51) | Defer | Holm p, both lower bounds |
| Opportunity creation, defense | 1,514 | +0.009 | −0.005 to +0.022 | −0.003 to +0.021 | 0.68 | −0.005 / +0.014 / +0.016 | 0.49 (0.38–0.57) | Defer | Holm p, both lower bounds |
| Fumbles lost per play, offense | 1,515 | +0.005 | −0.003 to +0.014 | −0.003 to +0.013 | 0.68 | +0.004 / +0.013 / −0.001 | 0.21 (0.02–0.36) | Defer | Holm p, both lower bounds |
| EPA per play, defense | 1,513 | +0.003 | −0.010 to +0.016 | −0.012 to +0.017 | 1.00 | −0.002 / −0.008 / +0.019 | 0.56 (0.45–0.65) | Defer | Holm p, both lower bounds, season signs |
| Finishing, defense | 1,511 | +0.002 | −0.004 to +0.008 | −0.004 to +0.009 | 1.00 | +0.006 / +0.006 / −0.006 | 0.21 (0.01–0.36) | **Close** | upper bound < δ |
| Fumbles lost per play, defense | 1,514 | +0.002 | −0.004 to +0.007 | −0.004 to +0.008 | 1.00 | −0.001 / +0.009 / −0.003 | 0.14 (−0.05–0.29) | **Close** | upper bound < δ |
| Interceptions per dropback, offense | 1,515 | +0.001 | −0.001 to +0.003 | −0.000 to +0.002 | 0.68 | −0.001 / +0.000 / +0.004 | 0.11 (−0.13–0.30) | **Close** | upper bound < δ |
| Interceptions per dropback, defense | 1,514 | −0.010 | −0.020 to −0.001 | −0.020 to −0.002 | 1.00 | −0.028 / −0.005 / +0.001 | 0.17 (−0.01–0.33) | **Close** | upper bound < δ (adding it hurts held-out fit) |

**Summary:**
- **Nominated for Increment 4:** success rate, offense only. Its predicted locus is checkpoint 4. By checkpoint, the partial R² is +0.047 / +0.055 / +0.037 / +0.017 at checkpoints 2 / 4 / 6 / 8, so the gain is largest early and fades as the incumbent accumulates games.
- **Closed:** finishing (defense), fumbles lost (defense) and interceptions per dropback (both units). Each one's primary upper bound is below δ = 0.01.
- **Deferred:** the other nine.
  - Success rate (defense), EPA per play (offense) and finishing (offense) meet every condition except the Holm-adjusted p.
  - Adjusted YPP (Stage A of the adjusted-YPP diagnostic) is deferred for both units. Its point estimates are positive, but both intervals span zero and δ.
- **Descriptive results** (2016–2017 and checkpoint 4; these never move a decision):
  - Success rate, offense, held-out partial R²: +0.022 in 2016 and −0.037 in 2017.
  - Success rate, offense, checkpoint-4 reliability: 0.54 (0.43–0.62).
  - Incumbent reliability at checkpoint 8: 0.63 (0.54–0.70) for offense and 0.55 (0.43–0.65) for defense.
- **Context, never nominated:**
  - Starting field position: −0.012 for offense (primary −0.023 to −0.002) and −0.001 for defense.
  - Joint opportunity creation + finishing: +0.014 for offense (primary +0.001 to +0.026, sensitivity +0.003 to +0.024), driven by finishing. Defense: +0.006 (−0.009 to +0.019).

**Coverage.** Coverage is met for every pair: pooled 97.5–97.9% of incumbent-eligible rows, and at least 91.8% at every checkpoint (the lowest is checkpoint 8). Of 1,548 offense and 1,546 defense incumbent-eligible rows, 33 and 32 leave for insufficient later games.

| Measurement | Other missing causes |
| --- | --- |
| EPA per play | `missing_ppa`: 2 offense, 1 defense |
| Finishing, offense | `failed_reconciliation`: 5 |
| Finishing, defense | `failed_reconciliation`: 2; `zero_denominator`: 1 |
| All others | none |

**Exclusion check (owner decision 1; descriptive).** Team-games dropped for unresolved attribution or failed reconciliation score more than included ones:

| Season | Excluded team-games | Excluded mean game total | Included mean game total |
| --- | ---: | ---: | ---: |
| 2015 | 20 | 65.1 | 56.5 |
| 2016 | 26 | 72.0 | 57.9 |
| 2017 | 26 | 66.7 | 55.6 |
| 2018 | 36 | 65.8 | 56.5 |
| 2019 | 22 | 59.0 | 55.8 |
| 2021 | 189 | 56.8 | 54.7 |

2021 excludes many more team-games (189) but with almost no scoring gap. Attribution failures before 2021 concentrate in high-scoring games, so finishing values there are slightly biased toward lower-scoring games. This informs interpretation only.

**Handed to Increment 4** (offensive success rate):
- the frozen definition (0.50 / 0.70 / 1.00 of needed yards with the goal-to-go rule, a ratings_lab parity test and the runner SHA-256 above)
- the evidence above
- predicted locus at checkpoint 4
- the exposure disclosure: 2018, 2019 and 2021 were already evaluated by Increments 1 and 2, the November possession audit and Closed V6's four- and five-factor stages, so this result is not independent of those findings

A nomination authorizes one controlled game-level comparison, not adoption.
