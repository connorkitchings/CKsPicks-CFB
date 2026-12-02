# Simple benchmarks for V6 forecasts

- **Status:** Draft. The owner authorized preparation on December 2. Scoring requires separate approval.
- **Implementation log:** Pending. Commit locally on `dev` after validation.
- **Decision:** Establish the accuracy of scores and schedule identity alone. Report these reference levels regardless of whether they beat operational V5. [Roadmap](../../planning/v6-roadmap.md) · [Research protocol](../2026-11-12/02-offseason-research-protocol.md)

| Model | Football inputs | Outputs and comparison |
| --- | --- | --- |
| Prior-anchored ridge | Earlier final points, opponent IDs, season classification and home/away role | Expected team points, total, home margin. Compare team MAE and signed bias overall and by role, total MAE against V5 and the training mean, and margin MAE against V5 and frozen P3. |
| Margin-of-victory Elo | Earlier final margin, win indicator, opponent IDs, season classification and home/away role | Home win probability and expected home margin. Compare log loss and Brier score against the registered probability baseline, and margin MAE against V5, P3 and ridge. |

## History and cutoff

A December 2 metadata check of the Preview CFBD capture catalog matched game-family and team entities by requested year or year/season URI. The local research source mirror was checked for year-tagged game, score, classification and team files. This was an availability check. It loaded no game rows.

| Season | Preview matching captures | Local source files tagged with season and relevant family |
| --- | ---: | ---: |
| 2010 | 0 | 0 |
| 2011 | 0 | 0 |
| 2012 | 0 | 0 |
| 2013 | 0 | 0 |
| 2014 | 0 | 0 |
| 2015 (positive control) | 220 | 2 membership-related files |

No verified contiguous warm-up ending in 2014 is available from those sources. Initialize both models in 2015, use its games for burn-in, and disclose that early tuning may favor faster updates while ratings settle. The catalog counts cover captures, not distinct games. If verified earlier games, team IDs and season classifications later appear, amend and freeze the history before scoring. Use only a contiguous period ending in 2014 for Elo initialization. [Historical inventory](../../data/historical_data_inventory.md)

Use final scores including overtime for FBS-involved regular-season games. Exclude 2020 and postseason throughout. Use the common pregame cutoff and eligible history from the point-in-time frame. Pin source, membership, timing and outcome hashes, reject incomplete keys and report exclusions before scoring. Both teams in a game receive the same cutoff. Unknown site defaults to the scheduled home role and gets a count. At a known neutral site remove home advantage. Retain identical keys within each comparator pair, publish counts for every target and report FBS-vs-FCS separately.

## Team identities, priors and weekly updates

- Use one evolving rating per FBS team and a shared FCS rating. For ridge the shared FCS opponent has distinct offensive and defensive effects. Games against FCS contribute to the participating FBS team's update and the shared FCS estimate. Weight each eligible game equally. **Limitation:** a single pooled FCS strength can misprice strong FCS opponents, so a close loss to a top FCS team moves the FBS team's rating as if the opponent were average FCS. Results report the FBS-vs-FCS residual by FCS opponent class. Use the classification for the game season. Initialize simultaneously at neutral strength when there is no class history. Afterward seed a newly promoted FBS team at the carried FCS level. A new FBS team without any verified earlier FBS status also receives that entry seed. An FBS team returning after a gap carries its own previous rating toward the appropriate class mean for each elapsed offseason. Reclassification to FCS uses the shared FCS state.
- Use class means estimated from earlier scores. At rollover, regress individual departures from their class mean by the chosen retention factor. Carry the single shared FCS level as its class mean. For ridge, use zero-centered team effects in the first season, anchored to a free scoring intercept. Its first forecast with no available scores uses the common cold-start scoring level of 24 points per team. Elo starts both classes at 1500. Count two offseason steps from 2019 to 2021, using the last available class means, and ingest zero 2020 games.
- Refit ridge **each forecast week** to current-season games completed and available strictly before that week's cutoff. Anchor effects on the preseason scores-only states. Fit two equally weighted team rows per game to final team points using league intercept + own offense + opponent defensive points allowed + signed home advantage. The role is +1 home, −1 away, zero at a known neutral site. Minimize sum of squared residuals plus alpha times summed squared deviations of team effects from priors. Carry the previous scoring intercept into an empty fold. Anchor intercept and home-role coefficient to their previous values with one pseudo-observation each (initial values 24 and 0). Carry final states from the last eligible season-end fit only into the following season.
- Elo forecasts read one immutable weekly state. Advance it between cutoffs with newly available completed games in chronological completion order, breaking ties by game ID. With home-adjusted rating difference `d`, use `p = 1 / (1 + 10^(-d/400))`. Add `K × multiplier × (home_result − p)` to the home rating and subtract it from the away rating. Use 1/0 for a home win/loss and 0.5 for a tie. The margin multiplier carries the rating-gap damping the [research program](../../planning/v6-research-program.md) cites for FiveThirtyEight and nfelo: it is scaled by `2.2 / (0.001 × winner_rating_gap + 2.2)`, where `winner_rating_gap` is the winner's home-adjusted pregame rating minus the loser's. Without damping, heavy favorites gain rating on every lopsided win and their ratings keep inflating. Ties use the undamped multiplier. For weekly score-margin forecasts, fit one zero-intercept least-squares coefficient from earlier eligible seasons' pregame `d` and final home margins. Every evaluation season uses a coefficient frozen before its first game. Report each fit's game count.

## Settings frozen before evaluation

2015 produces warm-up states. Each configuration gets chronological forecasts for 2016 and 2017. Fit any gap-to-points mapping solely on earlier seasons, including the 2015 pregame states for 2016. Select on pooled FBS-vs-FBS games in those two seasons. Disclose that their short histories destabilized earlier research. Freeze settings before generating any evaluation forecast for 2018 or later. Inputs exclude markets, V5 priors and 2026. The bounded grids below are design choices for this draft.

| Solver | Grid, in declared tie order | Selection loss |
| --- | --- | --- |
| Ridge | Alpha 10, 1, 100 (raw row-sum objective, unscaled identity columns); offseason retention 0.50, 0.75, 0.25 | Mean absolute error over both team scores |
| Elo | K 20, 10, 40; multiplier `max(1, ln(1 + abs(margin))) × 2.2 / (0.001 × winner_rating_gap + 2.2)` or constant 1 (damping belongs to the margin option, so the grid size is unchanged); home advantage 55, 0, 80 Elo points; offseason retention 0.50, 0.75, 0.25 | Mean win log loss with the protocol's probability clipping; omit ties from binary scoring and disclose their count |

Use the Cartesian product in table order and choose the first numerical tie (absolute loss difference at most 1e-12 from the minimum). Run the selected configurations on 2018, 2019 and 2021 and report 2022–2025 once. Keep the chosen settings fixed through both windows. Publish matched-key comparisons and season/week paired intervals under the registered protocol. Team-score metrics stay descriptive.

## Verification and results

Check that a later completion cannot change an earlier weekly forecast, a promoted team receives the carried FCS state, excluded seasons contribute zero rows, the same settings reach every evaluation fold, and the Elo margin slope only sees earlier-season outcomes. Validate inter-season reversion over the 2020 gap, home/away sign, neutral venue, score sum/difference identities and the independent matched-key populations. Pin all receipts, scripts, settings and the tuning and evaluation windows before the registered scoring looks.

**Results:** Pending. Follow the [checkpoint workflow](../../planning/v6-checkpoints.md), link immutable artifacts and ledger entries here, and record the decision and result link on the roadmap. Material changes require a dated amendment before scoring.
