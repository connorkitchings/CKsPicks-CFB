# G1 postgame win expectancy from football performance

- **Status:** Approved
- **Created:** 2026-11-29
- **Planner:** Sol
- **Approval source:** Owner approved the two-contract design in the November 29 planning chat and authorized persistence with “go,” including the clarification on finishing efficiency.
- **Baseline:** Local `dev` at `c8bf0018`. [Program and owner decisions](../../planning/v6-research-program.md), [P5 inventory](../../research/probabilistic-modeling-2026-11.md), [research protocol](../2026-11-12/02-offseason-research-protocol.md).
- **Implementation log:** `session_logs/YYYY-MM-DD/NN-g1-postgame-win-expectancy.md` on execution date.
- **Commit policy:** Separate local planning commit. Terra commits the research implementation and evidence locally on completion.

## Goal and entry gate

Estimate home win probability given the two teams' completed-game performance. Measure whether play efficiency, explosive plays and starting field position add information beyond five raw box-score statistics. Acceptance requires an honest paired evaluation and evidence of time and feature provenance. A result favoring the simpler model is valid.

Start after the **verified 2026-12-13 final close**. G1 can proceed independently of the F1–F4 winner. Read only pinned development-season Silver and allowlisted football measurements. Write diagnostic artifacts only to isolated local lab storage. Exclude 2020, postseason, 2026 outcomes and market data. Production, lake, ratings, schema, web, protocol edits, in-game WP and adoption decisions are outside scope.

## 1. Assemble and audit the matrices

Construct one row per completed decisive regular-season game keyed by `(season, week, game_id)`. Reconcile scheduled home and away team IDs and season-specific population. Obtain the label from the sign of final home minus away points in a separately keyed outcome table. Keep outcome, benchmark and source timing evidence separate from the predictor allowlist. Apply the project point-in-time assembly rules to each fold and source revision.

| Matrix | Exact features and derivation |
| --- | --- |
| Raw | From Silver `team_game_stats`, require one verified row for each scheduled team. Parse `total_yards`, `turnovers` committed, `rushing_attempts`, `possession_time` in seconds, and `first_downs`. Compute home minus away for each in the named units. Validate count types, nonnegative counts and valid possession durations (minutes and seconds with seconds below 60, or a value with an explicitly documented unit). |
| Enriched | Include the five raw differences and three additional home-minus-away differences. For each offense, compute the fraction of eligible plays with `success=1` and the fraction with `explosive=1`. Use the repository's `is_drive_play` eligibility and separate non-null indicator denominators. Reuse the enrichment definitions, including the 15-yard rushing and 20-yard passing explosive thresholds. For each distinct offensive drive with an eligible play and valid start, compute `100 − start_yards_to_goal` in yards from the offense's own goal line. Average once per drive, then difference the two team means. |
| Evaluator only | Final game result, CFBD `home_postgame_win_probability`, population, and confirmed OT status for slices. No CFBD probability is a predictor, target for training, transformation input or model-selection signal. |

Retain regulation and overtime contributions to match the full-game box. Do not apply a score-derived garbage-time mask. Join plays and drives on the pinned season/game, drive identifier and offense identity, checking agreement with the opponent. Reject duplicate keys and mismatched identities. For a missing side, malformed field, missing drive start or undefined indicator, record the field, denominator, affected game count and disposition. A zero team denominator makes the enriched game ineligible. Do not fill missing measurements with zero. Keep ambiguous OT metadata out of OT slice reporting and count it.

P5 found the five raw fields populated in 2022–2025. Verify parseability, both-team pairing, classification and coverage by season and population, including **all earlier fitting seasons**. Omit finishing efficiency (points per scoring opportunity) because it directly uses points that determine the same game's outcome. Also exclude final and period scores, scoring summaries, observed winner, team identities as predictors, pregame ratings, markets, provider WP and PPA. Score-dependent quantities may serve label or audit checks only.

## 2. Fit expanding-window diagnostics

- Score 2022, 2023, 2024 and 2025 separately. For each season fit only on eligible **strictly earlier seasons** from 2015–2019 and 2021 onward, with a minimum of three. Exclude all games of the scored season from model fitting, scaling and tuning. Record season lists, row counts, eligibility and exclusions for each fold. Missing historical coverage blocks a full-headline claim.
- Freeze two L2 logistic regressions with intercept, `C=1`, predicting the binary home win. Standardize each feature using only that fold's training mean and standard deviation. For zero training variance use unit scale. Train both models on the same enriched-eligible FBS–FBS rows and compare them on exactly the same held-out games. The raw model can also score raw-eligible games with missing enrichment. Report that larger population and its coverage separately.
- Score FBS–FCS as a distinct secondary population using the frozen models. Report it separately from the FBS–FBS headline. Keep a row manifest with input revisions, code hash, feature definition hash, model hash, fit-through season and source availability provenance. Hash predictions before opening the benchmark join.

## 3. Evaluate on actual wins and define the F2 boundary

Compute log loss, Brier, accuracy, logistic recalibration intercept and slope, and reliability in fixed probability deciles (include counts and empty bins). Use the same log-loss clipping for both models and CFBD; use the P5 benchmark convention [0.001, 0.999] for that metric and retain original probabilities for Brier and reliability. Report raw versus enriched paired differences with two-sided 95% season-week block intervals, 2,000 common resamples and seed `20260928`. Report pooled and annual sample sizes, rates and coverage so a change in case mix is visible.

Join CFBD by game key only in the evaluator, after predictions are frozen. Require a finite probability in [0,1] for this comparison. Report absent/invalid benchmark counts and evaluate all three probability series **against actual winners on the identical intersection**. A missing benchmark affects this comparison only. Compare annual results and coverage, including 2025. CFBD's input lineage is uncertain. Its performance is descriptive and G1 has no F5 adoption gate.

For each diagnostic output retain game keys, probability, raw/enriched model ID, source revisions, feature and model hashes, completion evidence and the latest verified availability timestamp across required contributors. An authentic timestamp requires all contributors, including the final-game marker and the box. Mark backfilled rows with incomplete timing as reconstructed. A later-season fitting split prevents training leakage but does not prove a historical box was available by another game's kickoff.

G1 includes observed turnovers as performance. Neither G1 probability nor win minus G1 probability identifies causal turnover luck. Any F2 use requires its own approved turnover-neutral estimand and out-of-fold protocol. Require the source game to be final and every contributing source to have verified availability before the later target game's cutoff. A reconstructed row without that proof is ineligible. G1 itself supplies no rating input or update.

## Validation and handoff

Test possession-time parsing, home/away differences under reversal, neutral sites, duplicate or missing team rows, duplicate drives, drive start orientation and a missing or zero denominator. Use inputs covering regulation, OT and incomplete period evidence. Perturb held-out labels and benchmark probabilities independently and verify unchanged fitted parameters and prediction hashes for that fold. Refuse same-season and future-season fitting rows. Verify missing CFBD leaves the football diagnostic intact, backfilled inputs cannot qualify for a future F2 handoff, and raw/enriched paired comparisons use identical keys.

Deliver hashed input and output manifests, coverage and provenance tables, feature matrix specifications, deterministic fold and prediction hashes, the diagnostic report and a record of scoring looks. Run focused research tests, `git diff --check` and applicable project checks. Update contract status and the implementation log and commit locally. A fresh Terra task starts with the repository-local implement-plan skill and this exact contract. Record amendments with the reason, previous approach, revised approach and impact. Material changes to the feature set, estimand, benchmark role, timing or F2 boundary return to Sol.
