# Simple benchmarks for V6 forecasts

- **Status:** In Progress, December 3, 2026. The owner approved Increment 2 for implementation and isolated historical scoring on December 3, 2026 (session handoff approving this contract at commit `816cfa5c`). Nothing has been fitted or scored yet, and no ledger look exists for this family.
- **Implementation log:** `session_logs/2026-12-03/02-v6-increment2-benchmarks.md` (written at close).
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
| Neutral-site table | Built and pinned in preflight (below) | Pending |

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

## Results

Pending. Follow the [checkpoint workflow](../../planning/v6-checkpoints.md), link immutable artifacts and ledger entries here, and record the result link on the roadmap. Material changes require a dated amendment before scoring.
