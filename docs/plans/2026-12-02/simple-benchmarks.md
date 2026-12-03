# Simple benchmarks for V6 forecasts

- **Status:** Implemented, December 3, 2026. The owner approved Increment 2 for implementation and isolated historical scoring on December 3, 2026 (session handoff approving this contract at commit `816cfa5c`). Both looks are scored: ledger looks 3 and 4. See [Results](#results).
- **Implementation log:** `session_logs/2026-12-03/02-v6-increment2-benchmarks.md`.
- **Decision this settles:** none about adoption. The benchmarks set reference levels for Increment 4's matched comparisons. [Roadmap](../../planning/v6-roadmap.md) · [Research protocol](../2026-11-12/02-offseason-research-protocol.md)

## Question and what it settles

The ridge benchmark establishes how accurately final scores and opponent identities alone predict team points, totals and margins. The Elo benchmark does the same for win probability and margin. Report every comparison below, including those the benchmark loses. These are reference levels, not adoption candidates.

Increment 1's S1 control produced better FBS-vs-FBS totals than Step 4C's published F2 on both windows. That result is context only. It leaves open how much came from the fitting objective, scaling or effective regularization, and a claim about why S1 improved needs its own controlled comparison. This contract does not make that comparison. [Increment 1 results](../2026-11-19/pooled-team-score-totals-diagnostic.md#results)

| Model | Football inputs | Outputs and comparison |
| --- | --- | --- |
| Prior-anchored ridge | Earlier final points, opponent IDs, season classification and home/away/neutral role | Expected team points, total, home margin. Team MAE and signed bias overall and by role, total MAE against V5, the training mean and S1 (context), margin MAE against V5, frozen P3 and the training mean. |
| Margin-of-victory Elo | Earlier final margin, win indicator, opponent IDs, season classification and home/away/neutral role | Home win probability and expected home margin. Log loss and Brier score against the P1 probability baseline, and margin MAE against V5, P3 and ridge. |

## Pinned inputs

Verify each file's SHA-256 with `replay_frozen_p3._verified_file` before opening it. Read Parquet with `verify_v5_total_replay.read_frame`, which checks the season bounds in the file metadata before decoding rows. Paths are relative to the local research mirror (`CFB_LAB_LOCAL_ROOT`).

| Input | Path | SHA-256 |
| --- | --- | --- |
| Feature frame. Project only game keys, team names, `kickoff_utc`, `home_points` and `away_points`. No rating columns: the benchmark uses scores only. | `source/rebuild/6a/6a-rebuild-w5-20261007-r2/forecast/feature_frame.parquet` | `7cdfcfeb4e3748124ff13d722f70f072f1968020b34f59aea83134958c6beffd` |
| Postseason exclusions, leaving 8,520 regular-season games | `output/operational-v5-historical-2026-11-14/postseason_game_ids.json` | `99f1c2a70f9d0a79013bc08e8dcff891455b23bedc9d668d8be26620cdcb41b8` |
| Season team lists, 2015–2019 and 2021–2025 | `source/cfbd-2026-11-15/teams_<season>.json` | Pinned in `conf/research/offseason_2027/p3_reference.json` |
| Classification crosswalk stage manifest | `output/ratings-lab/v1/runs/28b3be0320d512ca/classification.json` | `499369b80e679f5eb3877d9f425950e8570a40b0de8b4fab6078d9654ed558b2` |
| Crosswalk game populations | `output/ratings-lab/v1/v6-foundation/classification/28b3be0320d512ca/game_population.parquet` | `6ec3c3ec53611f45e04fa822785297dc48f3ca656f6508800a8a401c2addeba8` |
| Crosswalk quarantine (zero quarantined games) | `output/ratings-lab/v1/v6-foundation/classification/28b3be0320d512ca/quarantine.json` | `855f7295d334368b2b568b66de36b71ac100be8e03667243c39ecb7bdc691ec1` |
| Neutral-site table (stage manifest) | `output/ratings-lab/v1/runs/simple-benchmarks-neutral-site-773ee2b62d74694a/neutral-site.json` | `0c926e5f6989e76f8b47c7c7b175712e8c0c9c80d4b4e67d1fb6385952d1ea01` |

Inputs exclude markets, V5 ratings and priors, and every 2026 row.

## Neutral-site source

- **Primary source, every season:** the Preview lake `fbs_involved_games` captures whose content SHAs the crosswalk manifest already pins in `metadata.input_refs`. Project `neutral_site` by `(season, game_id)`.
- **Second source, 2021–2025:** the local `output/ratings-lab/v1/diagnostics/fb0baf90841f51d42958665c/game_site_context.parquet`, hashed at build time (SHA-256 `b7a96e58dc671626ab18766d9af79303672fb5f9ddd5ccdf65abc41aeb9f868d` on December 3).
- **Join:** one-to-one on `(season, game_id)` against the 8,520 keys. Duplicate or extra keys fail the build.
- **Unknown:** a game is unknown if its flag is missing or null, or if the two sources conflict. Unknown games use the scheduled home role.
- **Receipt:** counts of verified neutral, verified non-neutral and unknown games by season, and conflicts by season.
- **Disclosure:** covering every key is not the same as carrying venue information. The early seasons may be mostly unknown, and V5 carries no venue information at all. Report that asymmetry with every benchmark-vs-V5 comparison.

## Assumed score availability

No completion timestamp exists. Kickoff + 6 hours is an **assumed availability time**, and this contract uses that phrase wherever it applies.

- **Week cutoff:** the earliest regular-season kickoff in that season and week. Both teams in a game share it.
- **Usable score:** from an earlier week, with its assumed availability time at or before the cutoff. Reuse `reanchoring.filter_cutoff_games` with `availability_buffer_hours=6.0`.
- **Elo update order** between cutoffs follows the assumed availability time, with ties broken by game ID.
- **Exclusions:** postseason and 2020 contribute zero rows. Week labels are used only inside the regular season, because postseason rows carry week 1.
- **Final scores** include overtime and come from the verified game outcomes.

## History and warm-up

A December 2 metadata check of the Preview CFBD capture catalog matched game-family and team entities by requested year or year/season URI. The local research source mirror was checked for year-tagged game, score, classification and team files. This was an availability check. It loaded no game rows.

| Season | Preview matching captures | Local source files tagged with season and relevant family |
| --- | ---: | ---: |
| 2010 | 0 | 0 |
| 2011 | 0 | 0 |
| 2012 | 0 | 0 |
| 2013 | 0 | 0 |
| 2014 | 0 | 0 |
| 2015 (positive control) | 220 | 2 membership-related files |

No verified contiguous history ending in 2014 is available from those sources. Both models initialize in 2015. **2015–2017 are warm-up only:** they produce rating states and earlier-season fits, but no settings are chosen on them, no comparisons are reported for them, and no look covers them. The catalog counts cover captures, not distinct games. [Historical inventory](../../data/historical_data_inventory.md)

## Team identities, priors and weekly updates

- Use one evolving rating per FBS team and a shared FCS rating. For ridge the shared FCS opponent has distinct offensive and defensive effects. Games against FCS contribute to the participating FBS team's update and the shared FCS estimate. Weight each eligible game equally. **Limitation:** a single pooled FCS strength can misprice strong FCS opponents, so a close loss to a top FCS team moves the FBS team's rating as if the opponent were average FCS. Results report the FBS-vs-FCS residual by FCS opponent class. Use the classification for the game season. Initialize simultaneously at neutral strength when there is no class history. Afterward seed a newly promoted FBS team at the carried FCS level. A new FBS team without any verified earlier FBS status also receives that entry seed. An FBS team returning after a gap carries its own previous rating toward the appropriate class mean for each elapsed offseason. Reclassification to FCS uses the shared FCS state.
- Use class means estimated from earlier scores. At rollover, regress individual departures from their class mean by the retention factor. Carry the single shared FCS level as its class mean. For ridge, use zero-centered team effects in the first season, anchored to a free scoring intercept. Its first forecast with no available scores uses the common cold-start scoring level of 24 points per team. Elo starts both classes at 1500. Count two offseason steps from 2019 to 2021, using the last available class means, and ingest zero 2020 games.
- Refit ridge **each forecast week** to current-season scores usable at that week's cutoff. Anchor effects on the preseason scores-only states. Fit two equally weighted team rows per game to final team points using league intercept + own offense + opponent defensive points allowed + signed home advantage. The role is +1 home, −1 away, zero at a verified neutral site. Minimize the raw row-sum of squared residuals plus alpha times summed squared deviations of team effects from priors (unscaled identity columns). Carry the previous scoring intercept into an empty fold. Anchor intercept and home-role coefficient to their previous values with one pseudo-observation each (initial values 24 and 0). Carry final states from the last eligible season-end fit only into the following season.
- Elo forecasts read one immutable weekly state. Advance it between cutoffs with newly usable games in assumed-availability order. With home-adjusted rating difference `d`, use `p = 1 / (1 + 10^(-d/400))`. Home advantage is zero at a verified neutral site. Add `K × multiplier × (home_result − p)` to the home rating and subtract it from the away rating. Use 1/0 for a home win/loss and 0.5 for a tie. The damped margin multiplier is `max(1, ln(1 + abs(margin))) × 2.2 / (0.001 × winner_rating_gap + 2.2)`, the rating-gap damping the [research program](../../planning/v6-research-program.md) cites for FiveThirtyEight and nfelo, where `winner_rating_gap` is the winner's home-adjusted pregame rating minus the loser's. Without damping, heavy favorites gain rating on every lopsided win and their ratings keep inflating. Ties use the undamped multiplier.
- **Elo margin slope.** Convert `d` to an expected home margin with one zero-intercept least-squares coefficient fitted on earlier eligible seasons' pregame `d` and final home margins only, and frozen before each evaluation season's first game. Report each fit's game count. The slope is a fitted coefficient, not a tuning setting.

## Frozen configurations

There is no tuning and no selection. Each model runs one configuration, fixed by the owner on December 3 as the first value of each drafted grid in its declared tie order. Amendment 10 (at least three earlier training seasons before any tuning) therefore never applies.

| Model | Frozen configuration |
| --- | --- |
| Ridge | Alpha 10; offseason retention 0.50 |
| Elo | K 20; damped margin multiplier (above); home advantage 55 Elo points; offseason retention 0.50 |

The same configuration reaches every fold of both evaluation windows: 2018, 2019 and 2021, then 2022–2025.

## Comparator forecasts and receipts

| Comparator | Window | Source | Status |
| --- | --- | --- | --- |
| Operational V5 | 2022–2025 | `output/regular-season-benchmark-2026-11-15/predictions_operational_v5.parquet`, SHA-256 `5651b023a440838b0901863f7629a8ffc913945f9b1768ecb23ce12e82370da2` | Pinned; Increment 1 total and margin parity 0.0 |
| Operational V5 | 2018/2019/2021 | `output/regular-season-benchmark-2026-11-15/early_predictions_operational_v5.parquet`, SHA-256 `d4f5946403f2f12a752abbd246d34f481d4a97c8654ef32b7f03df1d3e918570` | **Located, pending verification** |
| Frozen P3 margin | 2022–2025 | `predictions.parquet`, SHA-256 `4a60ff043e23e1e8acd52c949216c41477898751ef95899bf7e254c3c9ca0e25` | Currently only in a git-ignored worktree; copy into the mirror under its hash |
| Frozen P3 margin | 2018/2019/2021 | `replay_frozen_p3.replay` | Accepted only after the replay reproduces the pinned 2022–2025 file |
| P1 probability baseline | Both | `Phi(mu/sigma)` from V5's margin and variance | Reproduce before use (below) |
| Training means | Both | Total from the existing `baseline_fold`; home margin with the same earlier-seasons recipe (new) | Computed in the run |

- **Early V5 verification.** Preflight checks margin and total parity against the `baseline_fold` replay, within 1e-9 on matched keys. It also verifies the variance lineage: first show that the `evaluation._calibration_variance` recipe reproduces the pinned 2022–2025 variances, then require that the same recipe reproduces the early file's variances. If the early file fails, Elo's probability comparison on 2018/2019/2021 drops the P1 baseline and says so. The 2022–2025 comparison is unaffected.
- **P1 baseline.** Every matched game needs a finite, strictly positive variance. On 2022–2025, first reproduce the published P1 values on their overlapping keys: log loss 0.5612 and Brier 0.1913 on 2,264 decisive FBS-vs-FBS games in 2023–2025, with the clipping in `run_probabilistic_probes.py`. [Probability research](../../research/probabilistic-modeling-2026-11.md)

## Pre-fit verification

Each check fails closed before either model fits:

- exact one-to-one game keys, 8,520 regular-season games
- name-based team tiers agree with the crosswalk populations per season, totaling 2,199 FBS-vs-FBS games in 2018/2019/2021 and 2,998 in 2022–2025
- final points finite and summing to the total
- neutral-site receipt present and hash-matched
- every fit history obeys the assumed-availability rule
- adding a later result leaves every earlier forecast unchanged
- no 2026 row anywhere
- the 24 overtime-quarantined games do not block: their final points come from the verified game outcomes, which include overtime

Also validate inter-season reversion over the 2020 gap, home/away/neutral sign, promoted-team seeding at the carried FCS state, and the score sum/difference identities.

## Negative control

Run the ridge model in its frozen configuration with one fixed, declared seed. At each weekly fit cutoff, jointly permute the `(home_points, away_points)` pairs among the games usable at that cutoff. Team identities stay in place, and no future score can enter training. The season-end states that seed the next season's priors come from the same permuted chain. Score the control's forecasts on the **real** outcomes.

- **Report:** team, total and margin MAE for the control and the training mean, with the paired control-minus-training-mean gain and its interval, on each window and population. Also report the real ridge's gain over the control.
- **Interpretation:** an interval that includes zero, or that shows the control worse, is the expected result. A control that beats the training mean with the interval's lower end above zero is an **integrity failure**. It routes to leakage diagnosis before any benchmark result is interpreted.

## Scoring, uncertainty and looks

- **Probability scoring:** clip at `scoring.DEFAULT_CLIP` (0.001, 0.999). The protocol sets no clipping value. Ties are omitted from binary scoring and counted.
- **Intervals:** 2,000 bootstrap replicates of season/week blocks (seed `20260928`), with common resample indices across arms within each window. Also report game-level and team-clustered sensitivity intervals and a power disclosure.
- **Looks:** two, 2018/2019/2021 then 2022–2025, each run once from a pinned, clean commit. The negative control is reported inside each look. Ledger family `v6_simple_benchmarks`. Look numbers are assigned at execution.

## Reporting

All reporting is descriptive. No gate advances anything.

- **Ridge:** team MAE and signed bias, overall and by role; total MAE against V5, the training mean and S1 (context only); margin MAE against V5, P3 and the training mean.
- **Elo:** log loss and Brier against P1; margin MAE against V5, P3 and ridge.
- **Populations:** FBS-vs-FBS headline on matched keys within each comparator pair, with counts for every target. FBS-vs-FCS reported separately, by FCS opponent class.
- **Venue disclosure:** the neutral-site asymmetry against V5 accompanies every benchmark-vs-V5 comparison.
- **Consumer:** Increment 4's matched benchmarks.

## Preflight checklist

Each item produces a receipt before any look:

1. Neutral-site table built and pinned.
2. Early V5 parity and variance lineage.
3. P1 reproduction on 2022–2025.
4. P3 file copied into the mirror, and replay parity.
5. Input-hash receipt for every file above.

## Declaration and preflight receipts

Written December 3, 2026, after preflight and before either look. Nothing below was chosen after seeing a benchmark forecast: no ridge, Elo or permuted-ridge model was fitted on real data before this declaration.

**Code.** Runner `scripts/research/simple_benchmarks.py` (SHA-256 `f61b4c50862d9fc47c31d2954ce868f4c087084fb01a3ee29c0545740cb005b5`) and pure model module `scripts/research/simple_benchmark_models.py` (SHA-256 `4d04813b737f625fa626b3da7751ee21aa088c5b7762d74002ca232ac45e57d5`), implemented in commit `839fbecb`. Pinned config `conf/research/offseason_2027/simple_benchmarks.json` names both module hashes, the neutral-site stage and the preflight stage; `score` refuses unless each module's on-disk hash equals the config, the preflight receipt and `git show HEAD:<path>`.

**Shared declarations.**
- **Permutation seed:** `20261203`. Weekly fits use `default_rng([seed, season, week])`; season-end fits use `default_rng([seed, season, 99])`. The whole chain from 2015 is permuted.
- **Training means,** from all earlier regular-season games (both populations): home team points = mean home points, away team points = mean away points, total = their sum (checked equal to `baseline_fold`'s training mean within 1e-9), home margin = their difference. Being role-specific, the training mean carries the same home advantage the permuted control can learn.
- **Base rate:** the home-win rate over strictly earlier seasons' decisive regular-season games.
- **Team-score MAE unit:** the per-game mean of the home and away absolute errors, computed before paired gains and intervals.
- **Gain direction:** `gain = |comparator error| − |benchmark error|` (log loss and Brier: comparator loss − benchmark loss). Positive means the benchmark is better. For the control, `gain = |training-mean error| − |control error|`, so positive means the control is better.
- **Integrity flag:** set if any control-over-training-mean gain (team, total or margin; FBS-vs-FBS or FBS-vs-FCS) has a season/week block 95% interval whose lower end is above zero.
- **Intervals:** one `block_index_matrix` (seed `20260928`, 2,000 replicates) per window, population and matched key set, shared by every arm on that key set; the decisive-game key set for probabilities has its own. Game-level and team-clustered intervals come from `paired_summary`.

**Power (proxy; nothing fitted).** V5 against the training mean on the 2,199 FBS-vs-FBS games of 2018/2019/2021, and P1 against the base rate on the same games (none tied). MDE is two-sided 5% at 80% power from the season/week block SE.

| Proxy target | Mean (V5 − training mean) | Per-game SD | Block SE | MDE at 2,199 | MDE projected |
| --- | ---: | ---: | ---: | ---: | ---: |
| Team-score MAE | −1.339 | 4.289 | 0.0987 | 0.277 | 0.237 (2,998) |
| Total MAE | −0.192 | 1.913 | 0.0333 | 0.093 | 0.080 (2,998) |
| Margin MAE | −2.990 | 11.248 | 0.2494 | 0.699 | 0.598 (2,998) |
| Log loss, P1 − base rate | −0.117 | 0.463 | 0.0102 | 0.029 | 0.025 (2,998 decisive) |

The total-MAE row reproduces Increment 1's published proxy, which cross-checks the comparator path.

**Preflight receipts.** All from commit `839fbecb`, local mirror `CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6`, no R2 lab storage. Stage `ratings-lab/v1/runs/simple-benchmarks-preflight-839fbecbee6e/preflight.json`, SHA-256 `8f8a9244ffbb157e56e32ed94fafb35e2697267b2d0d9fcaf590e99a1eec9306`.

1. **Neutral-site table.** Built from the Preview lake `fbs_involved_games` captures, whose content SHA and version for every season equal the crosswalk manifest's `input_refs`, plus the second source for 2021–2025. Stage SHA-256 above; `neutral_site.parquet` `8d44e46a50439b85a18f55aa0975580039f6f83280188ec7ea760029de5fd57b`, `receipt.json` `7dc8a3f88fcadf8b20208e318c614e3302dbfbe071878beddcd6bbcf8e132e7b`. Every one of the 8,520 keys has a verified flag; there are zero unknown and zero conflicting games, so the early-season asymmetry the contract anticipated did not materialize. V5 still carries no venue information.

   | Season | 2015 | 2016 | 2017 | 2018 | 2019 | 2021 | 2022 | 2023 | 2024 | 2025 |
   | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
   | Neutral | 27 | 28 | 27 | 24 | 20 | 21 | 20 | 23 | 39 | 23 |
   | Non-neutral | 802 | 804 | 807 | 821 | 828 | 828 | 834 | 845 | 834 | 865 |

2. **Early V5 parity and variance lineage** (`early_v5.json` `3f41af692ee094eddf08b587875de0c0f7900d13032dbdab7d47f0e1e27c9cec`, `variance_recipe.json` `1864c57b3546acccde79e780a013222f33f67b64dd2838861df8fd6f97775de8`, `early_variance_lineage.json` `7d27e220466a80fc681315e7795f4364628517978f670622cfaa2d6ab69321b9`). The `_calibration_variance` recipe reproduced every pinned 2022–2025 variance and calibration count with gap 0.0. The early file's 2,542 keys equal the `baseline_fold` replay, with margin and total maximum difference 0.0. The early variances and counts also reproduce with gap 0.0, so **the early P1 comparison is available**.
3. **P1 reproduction** (`p1.json` `73b0d3bbcd09d80fff9a1585bd92e472542d718996146864eca930ae27489f84`): log loss 0.56116 and Brier 0.19126 on 2,264 games, rounding to the published 0.5612 and 0.1913.
4. **P3** (`p3.json` `3c5253e2b053f7524f089a89f3b8aa262ad13cb674b069712525a5c35bf21dcc`): the frozen file was copied, SHA-checked before and after, to `source/model-head-start-evidence/p3/predictions.parquet` (`4a60ff04…`). `replay` reproduced `p3` and `baseline` on all 3,483 keys with maximum difference 0.0. The early replay `early_p3.parquet` (`476ee55a0af9875f973b0b3bedec274eec5ec955434aaab6d1841121563af111`) covers 2,542 games, 2,199 FBS-vs-FBS.
5. **Input hashes and eligibility** (`input_hashes.json` `131029208b056a20bad95c796e8a1bbb795d4d5260524fca4ef570d34d9fbd75`, 24 inputs; `cutoffs.json` `1351680863d5952c13068423a6c763b4360e845a213202461356802bbadb5f0b`). All 152 week cutoffs and their usable-game sets obey the assumed-availability rule. The synthetic future-result invariance check passed for ridge, Elo and the permuted ridge (55 earlier forecasts compared each). Name-based tiers agree with the crosswalk on every game side, giving 2,199 and 2,998 FBS-vs-FBS games.

## Amendments

**December 3, 2026 (mechanical clarifications, before scoring).**
- **Preseason anchoring.** "Anchor effects on the preseason scores-only states" and "anchor intercept and home-role coefficient to their previous values" are read as the preseason state: each weekly ridge fit is a function of the carried preseason state and that cutoff's usable games only, not of the previous week's fit. An empty fold therefore returns the preseason values.
- **FCS opponent class** comes from the season team lists (`classification` of `fcs`, `ii` or `iii`), because the crosswalk's classification columns contain only `fbs` and `fcs`. In the pinned data every FBS-vs-FCS opponent is classed `fcs`, so the by-class breakdown has a single class.
- **Neutral-site extra keys.** After the pinned postseason exclusions, the second source still held one regular-season key outside the 8,520: 2024 game `401640992` (App State vs Liberty, not played). The primary lake marks it not completed, and the crosswalk population is defined as the lake's regular-season completed games. The join therefore also excludes, before any key check, keys the primary lake marks as not regular or not completed, and lists them in the receipt (only this one). Any other extra key still fails the build.
- **Window history caps.** The early look filters the frame to seasons ≤ 2021 before any benchmark fit; the headline look replays 2015–2021 to initialize states and forecasts 2022–2025. Each look writes `predictions.parquet` and `fits.parquet` before computing `metrics.json`.

**December 3, 2026 (integrity rule, owner decision after the early look and before the headline look).** This rule change was made after the early look's results were seen, and is disclosed as such.
- **Trigger.** The early look (ledger look 3) set the declared integrity flag on FBS-vs-FCS only. There, the permuted control beat the training mean on team-score MAE (+1.50, block 95% +0.85 to +2.24) and margin MAE (+3.43, +1.88 to +5.29). On FBS-vs-FBS the control lost to the training mean on every target.
- **Diagnosis, from the saved `predictions.parquet` and `fits.parquet` only.** There was no future-score leakage: none of the 180 weekly fits used a score whose assumed availability falls after its cutoff, and the control's team effects average near zero for both the FCS entity and the FBS side. The edge comes from the home-role coefficient. The shuffle keeps each `(home_points, away_points)` pair together, so the control learns the current season's home margin among games already played. Early in a season that pool is dominated by FBS-home-vs-FCS games: 49% of 2018's week-1 games, with a pool home margin near 18 points. The control's coefficient tracks that share (correlation 0.92 across early-window weeks), peaking in weeks 2–4. Those same weeks hold 177 of the 343 FBS-vs-FCS games, all but one hosted by the FBS team. The training mean is one constant per season (home margin 7.45), so it cannot follow this schedule composition. This is legitimate structure the shuffle preserves, not leakage.
- **Amended rule.** The integrity rule now applies to FBS-vs-FBS only: an integrity failure is a control-over-training-mean gain on team, total or margin MAE in FBS-vs-FBS whose block 95% lower end is above zero. FBS-vs-FCS control comparisons are reported descriptively, with this diagnosis. The runner is unchanged: it still writes the original all-population flag and the list of triggering comparisons in `metrics.json`. Results report both. The early look's FBS-vs-FBS control passed the amended rule.
- **Consequence.** FBS-vs-FCS benchmark gains over the training mean must be read with this caveat, because a constant training mean cannot follow early-season schedule composition. Comparisons against V5, P3, P1, S1 and the base rate are unaffected. The headline look runs from the commit that adds this amendment; the early look stays pinned to commit `ee58a69b`.

## Results

Scored December 3, 2026. All reporting is descriptive; no gate advances anything. The ridge and Elo forecasts are reference levels for Increment 4. Both windows were examined before these looks, so they are not independent confirmation.

**Summary (FBS-vs-FBS).**
- **Ridge totals beat V5 on both windows.** Total MAE gain +0.78 on 2018/2019/2021 (block 95% +0.54 to +1.04) and +0.65 on 2022–2025 (+0.48 to +0.82). Ridge also beat the training mean and Increment 1's S1 (context only) on totals.
- **Ridge team scores** beat V5 on 2018/2019/2021 (+0.26, +0.11 to +0.41). On 2022–2025 the gain was +0.13 (−0.002 to +0.25).
- **Ridge margins** tied V5 on both windows (+0.03 and −0.17, both intervals spanning zero) and lost to frozen P3 on both (−0.39 and −0.58).
- **Elo probabilities** tied P1 on 2018/2019/2021 (log loss −0.002, −0.014 to +0.012) and were worse on 2022–2025 (log loss −0.016, −0.026 to −0.005; Brier −0.005, −0.009 to −0.0005). Both windows beat the earlier-outcome base rate by a wide margin.
- **Elo margins** were the weakest of the margin forecasts on 2022–2025: worse than V5 (−0.31), P3 (−0.72) and ridge (−0.14, interval reaching +0.006). On 2018/2019/2021 Elo beat ridge (+0.18) and tied V5 and P3.
- **Negative control:** on FBS-vs-FBS it lost to the training mean on every target in both windows, so the amended integrity rule passed. The declared all-population flag triggered on FBS-vs-FCS team and margin in both windows; that is the schedule-composition effect diagnosed in the integrity amendment above, and those comparisons are descriptive.

**FBS-vs-FBS paired gains.** Gain = comparator error − benchmark error; positive means the benchmark is better. Intervals are season/week block 95%; game-level and team-clustered sensitivity intervals are in `metrics.json`.

| Benchmark, target | Comparator | 2018/2019/2021 (n 2,199): MAE bench / comp, gain [block 95%] | 2022–2025 (n 2,998): MAE bench / comp, gain [block 95%] |
| --- | --- | --- | --- |
| Ridge, team | V5 | 9.840 / 10.099, +0.259 [+0.110, +0.412] | 9.458 / 9.585, +0.128 [−0.002, +0.246] |
| Ridge, team | Training mean | 9.840 / 11.438, +1.598 [+1.462, +1.740] | 9.458 / 10.839, +1.382 [+1.262, +1.505] |
| Ridge, total | V5 | 13.146 / 13.928, +0.782 [+0.539, +1.037] | 12.839 / 13.490, +0.651 [+0.477, +0.821] |
| Ridge, total | Training mean | 13.146 / 14.120, +0.975 [+0.738, +1.220] | 12.839 / 13.802, +0.963 [+0.752, +1.168] |
| Ridge, total | S1 (context) | 13.146 / 13.794, +0.648 [+0.395, +0.912] | 12.839 / 13.203, +0.364 [+0.218, +0.501] |
| Ridge, margin | V5 | 14.119 / 14.144, +0.025 [−0.289, +0.322] | 13.519 / 13.345, −0.174 [−0.411, +0.055] |
| Ridge, margin | P3 | 14.119 / 13.729, −0.390 [−0.683, −0.116] | 13.519 / 12.938, −0.582 [−0.894, −0.315] |
| Ridge, margin | Training mean | 14.119 / 17.134, +3.014 [+2.696, +3.369] | 13.519 / 16.111, +2.592 [+2.310, +2.886] |
| Elo, margin | V5 | 13.941 / 14.144, +0.203 [−0.108, +0.523] | 13.659 / 13.345, −0.314 [−0.584, −0.050] |
| Elo, margin | P3 | 13.941 / 13.729, −0.212 [−0.500, +0.065] | 13.659 / 12.938, −0.721 [−1.064, −0.411] |
| Elo, margin | Ridge | 13.941 / 14.119, +0.178 [+0.050, +0.298] | 13.659 / 13.519, −0.139 [−0.277, +0.006] |
| Elo, log loss | P1 | 0.5636 / 0.5621, −0.0015 [−0.0140, +0.0116] | 0.5846 / 0.5689, −0.0157 [−0.0264, −0.0053] |
| Elo, log loss | Base rate | 0.5636 / 0.6795, +0.1159 [+0.1024, +0.1305] | 0.5846 / 0.6821, +0.0975 [+0.0841, +0.1125] |
| Elo, Brier | P1 | 0.1902 / 0.1901, −0.0001 [−0.0052, +0.0049] | 0.1989 / 0.1943, −0.0046 [−0.0088, −0.0005] |
| Elo, Brier | Base rate | 0.1902 / 0.2431, +0.0529 [+0.0469, +0.0594] | 0.1989 / 0.2444, +0.0454 [+0.0393, +0.0521] |

No FBS-vs-FBS game in either window is tied, so all 2,199 and 2,998 games are scored for probability. The ridge team-score gain over V5 on 2022–2025 has a game-level interval above zero (+0.024 to +0.232) but block and team-clustered intervals that reach zero.

**Role-level team scores, FBS-vs-FBS (MAE, signed bias = forecast − actual).** Ridge is nearly unbiased by role: home +0.51 and away −0.71 (2018/2019/2021), home +0.48 and away −0.66 (2022–2025). V5's bias is home +0.81 and away −0.87, then home +1.49 and away +0.28. The training mean over-predicts home points by +2.31 and +2.86.

**Negative control, FBS-vs-FBS** (gain = training-mean error − control error; positive would mean the control is better):

| Target | 2018/2019/2021 | 2022–2025 |
| --- | --- | --- |
| Team | −0.562 [−0.729, −0.418] | −0.606 [−0.752, −0.464] |
| Total | −0.378 [−0.529, −0.228] | −0.154 [−0.294, −0.014] |
| Margin | −1.396 [−1.764, −1.045] | −1.866 [−2.238, −1.514] |

Real ridge beat the control on every FBS-vs-FBS target: team +2.16 and +1.99, total +1.35 and +1.12, margin +4.41 and +4.46 (all block intervals above zero).

**FBS-vs-FCS (343 and 485 games, all opponents classed `fcs`).**
- Ridge beat V5 on team scores (+0.55, +0.07 to +0.98; +0.80, +0.42 to +1.11). On margins the gain was +1.03 (−0.33 to +2.39) and +1.39 (+0.65 to +2.14). Totals tied V5 (+0.26; −0.07).
- Ridge margins tied P3 (−0.44; −0.48).
- Elo margins were worse than ridge (−1.97; −0.89) and P3 (−2.41; −1.38), and tied V5.
- Elo probabilities: log loss +0.028 (−0.025 to +0.077) and +0.045 (+0.003 to +0.078) against P1; Brier +0.013 and +0.014.
- The control beat the training mean on team (+1.50; +1.66) and margin (+3.43; +3.69) but not on totals (−0.17; −0.25). This is the diagnosed early-season home-margin effect. Every FBS-vs-FCS comparison against the training mean is descriptive. The pooled FCS limitation applies: a single shared FCS strength cannot separate strong from weak FCS opponents.

**Elo margin slopes** (zero-intercept fit on earlier seasons only, frozen per season): 0.0760 (2018, 2,495 games), 0.0756 (2019, 3,340), 0.0730 (2021, 4,188), 0.0718 (2022, 5,037), 0.0717 (2023, 5,891), 0.0703 (2024, 6,759), 0.0688 (2025, 7,632). Both looks produced identical 2016–2021 slopes, consistent with the early look's history cap and a deterministic chain.

**Limitations.**
- **Venue asymmetry against V5.** Ridge and Elo use 170 verified neutral-site games in these windows (65 early, 105 headline); V5 carries no venue information. Every benchmark-vs-V5 comparison carries this asymmetry. No game had unknown or conflicting venue information.
- **Pooled FCS.** All FCS opponents share one strength, and every FBS-vs-FCS opponent in the pinned data is classed `fcs`, so there is no by-class contrast.
- **Assumed availability.** Kickoff + 6 hours stands in for the missing completion time. No fit in either look used a score whose assumed availability falls after its cutoff (90 and 152 weekly fits per model).
- **Exposure.** Both windows were examined before these looks, so these are reference levels, not independent evidence. S1 is historical context only.
- **Integrity rule.** The rule was restricted to FBS-vs-FBS after the early look, with owner approval; see the integrity amendment above.

**Run identity and evidence.**
- **Commits:** look 3 (early) from `ee58a69bd7684e4cdfdf409bd18d1f6a46b57a72`, which holds the declaration and receipts. Look 4 (headline) from `7db2931302ceff87e25f7339f6e5c80c0189715a`, which adds only the integrity amendment. The module hashes are unchanged across both and match the pinned config, the preflight receipt and `git show` at each commit.
- **Ledger** (`ratings-lab/v1/ledger/offseason_2027_v1/`, family `v6_simple_benchmarks`, arm `ridge_elo`, control arms `ridge_permuted` and `training_mean`). `ledger.read_all` verifies a chain of four looks; this family added exactly looks 3 and 4.
  - Look 3, `simple-benchmarks-early-ee58a69bd768`: entry `000003.json`, SHA-256 `6c1fabae979f5af022b4245b3c329b5c68f3272032d60d7cfc34bd28b6e9f5df`.
  - Look 4, `simple-benchmarks-headline-7db2931302ce`: entry `000004.json`, SHA-256 `a400e4220b04e02cd42d43711596b3453048b600c06dafb98684d1ad35340e40`.
- **Outputs** (create-once, under `ratings-lab/v1/runs/<run identity>/`), verified through `stage_at`:
  - Early: `predictions.parquet` `549723d1834b945f9a5a945001e9db2922e5623b7199f03cf551b5c3b846f6da`, `fits.parquet` `97c170777c4439825f3a6074a48aa4fdc0455807d2df18ce001b532db0aadd57`, `metrics.json` `917df4c9f61c059f5e7d84efe908ec879528c740003eda84c71b6356d9ac66e4`, `scoring.json` `c4d5e1f8600ac9f3d86038d6511b143fb94986f1bb4170bb6061f1cc5885706b`.
  - Headline: `predictions.parquet` `82313a933e31cf3f6d08fcaccba32ac017b632436dbc54b2a606dee6a98686ea`, `fits.parquet` `dc80dbc127c04e515fffc3a1c101d09ce28f3ee579044c1fc4977ae57a0a4625`, `metrics.json` `a27b2585a59cf3cfe1836c24e0d6b109097214dccd9c9df8d67f260f358a1e53`, `scoring.json` `1d112f6bc975c4e0896d3cbcfb2fd248867419f2293ed62cb232d9c81daa0ece`.
- **Checks, from saved outputs only:** 2,542 games (2,199 FBS-vs-FBS) for 2018/2019/2021 and 3,483 (2,998) for 2022–2025; every prediction finite; only window seasons scored; the 24 input hashes in each ledger entry match the files present in the mirror. No 2026 row was read, and no R2 lab storage was used.

**Reference forecasts for Increment 4.** Per-game `ridge_home`, `ridge_away`, `ridge_total`, `ridge_margin`, `elo_p`, `elo_margin` and the matched comparators (V5, P3, P1, training mean, base rate, S1) are in the two `predictions.parquet` files above. Read them by SHA-256 from the local mirror (`CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6`).
