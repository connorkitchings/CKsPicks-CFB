# Step 1.5 Track O: G4a approval request

Status (2026-12-24): **approved with amendments and executed** ([amendment A8](../2026-12-23/step15-game-history-ledger.md), [results](step15-track-o-g4b-request.md)). Both "No" defaults stood: 2026 Weeks 7 to 15 were not read. The text below is what was requested.

## Finding that changes the draft

The Track O draft holds 2026 Weeks 9 to 12 only. The registered Phase F population is **2026 Weeks 7 to 15** (amendment 22, corrected to 445 games) in the [research protocol](../2026-11-12/02-offseason-research-protocol.md), and the protocol relies on those outcomes not having been accessed for any Phase F candidate. The draft would read Weeks 7, 8 and 13 to 15. This request therefore holds all of Weeks 7 to 15 by default.

## Decisions

1. **Approve G4a as scoped below?**
2. **May Track O read 2026 Weeks 9 to 12 scores and published grades?** Default: **No**.
3. **May Track O read 2026 Weeks 7, 8 and 13 to 15?** Default and recommendation: **No**.

A "Yes" to 2 or 3 exposes outcomes the holdout protects. Record it in the Phase F exposure disclosure before any read. Silence means No.

## What G4a would authorize

1. **Offline code first:** the two event types, `OutcomeReadPolicy`, version-order and conflict logic, source adapters and a dry-run command, tested on synthetic data and independently reviewed. None of this exists yet. Reads run only from the reviewed commit, which is named in the session log before the first read.
2. **The read-only dry run** below, into a private scratch directory.

## Population

| Season | Games read | Held or excluded |
|---|---|---|
| 2025 | All registered games (934: 808 FBS-vs-FBS, 126 FBS-vs-FCS) | None |
| 2026 | The 329 FBS-vs-FBS regular-season games of Weeks 0 to 6, as an explicit `game_id` list taken from the ledger's `schedule_game` events | Weeks 7 to 15 (446 scheduled, recorded as `held`), 8 CFP games, FBS-vs-FCS (not in the ledger) |
| 2015 to 2024 | None | A later, separate request |

The 2026 filter is a game ID list, not a week number: CFP games carry week 1.

## Exact reads

Columns are those listed here and nothing else. `spread_result`, `total_result`, `season_release_history`, `season_release_system_stats`, `system_stats`, held R2 objects, CFP outcome fields and Preview tables are never read.

### Production Neon, login `cks_prod_pipeline`, scope `history-read`

That login can also write. Read-only is enforced by the tool's read-only transactions, not by the role.

| Table | Outcome columns | Identity and ordering columns | Filter, applied in SQL |
|---|---|---|---|
| `season_release_game_results` | `release_id, game_id, home_points, away_points, completion_state, source_dataset_version_id, scored_at` | from `season_release_games`: `release_id, game_id, season, week` | Population above |
| `season_release_prediction_grades` | `release_id, run_id, game_id, target, market_snapshot_id, market_quote_id, side, result, profit_units, grading_version, graded_at` | same | same |
| `game_results` | `game_id, home_points, away_points, scored_at` | from `games`: `game_id, season, week` | same |
| `prediction_grades` | `run_id, game_id, target, market_snapshot_id, market_quote_id, side, result, profit_units, grading_version, graded_at` | from `prediction_runs`: `run_id, season, week` | same |
| `season_releases` | none | `release_id, environment, season, active_week, status, created_at, activated_at` | Seasons 2025, 2026 |
| `ops.activation_history` | none | `activation_id, environment, season, week, run_id, action, activated_at` | same |
| `catalog.dataset_versions` | none | `dataset, version_id, uri, content_sha, state, as_of` | `dataset = 'game_outcomes'` |

### Archived release bundles, scope `archive-read`

| File | Columns | Opened only when |
|---|---|---|
| `finals.parquet` | `season, game_id, home_points, away_points` | 2025, or a 2026 bundle with `active_week` of 6 or less |
| `grades.parquet` | `season, week, game_id, target, benchmark_type, side, point, price, quote_id, snapshot_id, result, units` | same |

Later 2026 bundles are cumulative and contain held weeks, so they are not downloaded. There may be no 2026 bundle that qualifies; 2026 then comes from Neon and the lake only.

### Lake `game_outcomes`, scope `lake-read`

Columns `season, game_id, completed, home_points, away_points`. 2025 versions, and 2026 versions whose `as_of` is before the first Week 7 kickoff (2026-10-13T23:00Z). A later 2026 version contains held weeks and is not downloaded.

Neon, archive and lake credentials never share a process. The serving-row CSV export is not read.

## Dry-run outputs

In a mode-700 scratch directory, outside the repository:

- proposed `result_recorded` and `grade_recorded` events, built twice and compared byte for byte;
- row counts per source and filter, including which sources hold nothing;
- coverage by season, population and season type, with each absence given one reason (`not_completed`, `source_absent`, `ungraded_no_line`, `forecast_absent`, `identity_unmatched`, `held`);
- counts of conflicts, corrections and grades that match no single forecast;
- measured ledger bytes and Neon projection size from a disposable database, against the 160 MiB cap;
- Production size and write counters before and after.

Committed evidence holds counts, sizes and digests only: no scores and no grade results. No accuracy, ATS, win-loss or residual figure is computed. The scratch files are kept until the G4b decision, then deleted.

The run stops on any held row reaching the process, an unapproved column, a non-deterministic rebuild or a changed write counter.

## What G4a does not authorize

R2 writes (G4b), migration 0032 or any Neon load on Preview or Production, reads of held weeks or 2015 to 2024, metrics or evaluation, lake or release catalog changes, new roles or grants, pruning, website changes or a push.
