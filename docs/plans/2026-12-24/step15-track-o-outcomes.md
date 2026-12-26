# Step 1.5 Track O: outcomes and published grades

- **Status:** G4a and G4b complete (2026-12-24, [amendments A8 and A9](../2026-12-23/step15-game-history-ledger.md)). Outcomes are in the R2 ledger at sequence 8 ([evidence](evidence/track-o-g4b/README.md)). Loaded on Preview ([evidence](evidence/track-o-preview/README.md)) and Production ([evidence](evidence/track-o-production/README.md)). Migration 0032 was applied to Preview and Production and the ledger certified at sequence 9 on 2026-12-26 ([certification](../2026-12-25/evidence/step15-0032/README.md#certification-at-sequence-9-step-15-closeout)).
- **Parent:** [Step 1.5 contract](../2026-12-23/step15-game-history-ledger.md) (Stage 7).
- **Comes after:** the Track L G3 decision. G4a is a separate later decision and is not part of the G3 request.

## Goal

Add final scores and published grades to the append-only ledger, with source provenance, corrections and conflicts preserved. Storage only: no accuracy, ATS, residual or other metric is computed.

## 2025 population

Verified from committed evidence ([reconciliation](../2026-12-23/evidence/track-l-dry-run-remediated/reconciliation.json), [receipts](../2026-12-23/evidence/track-l-dry-run-remediated/receipts-summary.json)). The registered 2025 schedule is 934 games, not 794.

| 2025 group | Registered | In ledger, with a forecast | No forecast, not in ledger |
|---|---:|---:|---:|
| FBS-vs-FBS, regular | 762 | 762 | 0 |
| FBS-vs-FBS, postseason | 46 | 0 | 46 |
| FBS-vs-FCS, regular | 126 | 32 | 94 |
| **Total** | **934** | **794** | **140** |

The registered data has no 2025 FBS-vs-FCS postseason games. Adding the 140 missing `schedule_game` events needs an identity read G4a does not list, so it is a G4b decision; G4a reports them from the preserved inventory. A schedule-only game is reported as `forecast_absent`; that says nothing about whether its outcome exists. Outcome availability is classified separately.

2026 stays `universe_incomplete`: 775 FBS-vs-FBS regular games and 8 CFP identities are in the ledger, and 2026 FBS-vs-FCS games are not.

## Sources and column allowlists

Only these columns are decoded (the two bundle frames and the CSV export are not opened under A8). `spread_result` and `total_result` are excluded everywhere: they depend on a line, so they are grade information without a benchmark.

Column names were checked offline against `contracts/schema.sql`, `season/grading.py`, `data/silver/contracts.py` and `season/inputs.py`. Whether each source actually holds rows for a season is **not verified** and is measured in the G4a dry run.

| Source | Outcome columns | Identity columns for filtering and ordering |
|---|---|---|
| Neon `season_release_game_results` | `release_id, game_id, home_points, away_points, completion_state, source_dataset_version_id, scored_at` | `season_release_games`: `release_id, game_id, season, week` |
| Neon `season_release_prediction_grades` | `release_id, run_id, game_id, target, market_snapshot_id, market_quote_id, side, result, profit_units, grading_version, graded_at` | same |
| Neon `game_results` (legacy) | `game_id, home_points, away_points, scored_at` | `games`: `game_id, season, week` |
| Neon `prediction_grades` (legacy) | `run_id, game_id, target, market_snapshot_id, market_quote_id, side, result, profit_units, grading_version, graded_at` | `prediction_runs`: `run_id, season, week` |
| Neon `season_releases` | none | `release_id, environment, season, active_week, status, created_at, activated_at` |
| Neon `ops.activation_history` | none | `activation_id, environment, season, week, run_id, action, activated_at` |
| Archived bundle `finals.parquet` | `season, game_id, home_points, away_points` | release identity from the bundle |
| Archived bundle `grades.parquet` | `season, week, game_id, target, benchmark_type, side, point, price, quote_id, snapshot_id, result, units` | release identity from the bundle |
| Lake `game_outcomes` | `season, game_id, completed, home_points, away_points` | `catalog.dataset_versions`: `dataset, version_id, uri, content_sha, state, as_of` |
| Serving-row CSV export (`prune-2026-12-13`) | **not read by default** (cumulative files contain held weeks) | |

Never read: `season_release_history`, `season_release_system_stats`, `system_stats`, held R2 objects, CFP outcome fields, Preview tables.

A new `OutcomeReadPolicy` enforces this table and needs the G4a reference to construct. `HistoryReadPolicy` stays outcome-blind, so Track L adapters keep refusing outcomes.

## Research holds

Approved rule (A8). The registered Phase F population is 2026 Weeks 7 to 15.

1. The population is a committed explicit `game_id` list. Every Neon outcome query restricts season and game identity to it inside SQL, so other rows never leave the database.
2. One lake object is opened: the 2025 `game_outcomes` version pinned on 2026-10-04, after its independent pre-cutoff provenance and raw digest are checked. No 2026 lake outcome object is opened.
3. No release bundle and no serving CSV export is opened.
4. Held keys are refused by the existing deny set regardless of the other rules.
5. The 446 games of Weeks 7 to 15 are `held`, never missing. CFP outcomes are excluded (8 identities).

Because eligible sources are skipped, a result or grade not found in the sources read is `NOT_VERIFIED`, not missing.

## Events and identity

Two new event types, `result_recorded` and `grade_recorded`. The outcome-key refusal in `season/history/events.py` is relaxed for these two types only.

**Result**

- Logical key: `(season, game_id, source_family)`. Families: `release` (release tables and bundle finals), `legacy` (legacy Neon table), `lake` (`game_outcomes`).
- Content: `home_points`, `away_points`, `completion_state`. Source timestamps and dataset references go in evidence, not content, so restamped copies deduplicate.
- A current result is shown only when every family that has the game agrees. Otherwise the game is `conflicted` and no value is chosen.

**Grade**

- Logical key: digest of `(season, game_id, target, forecast_id, grading_version, benchmark_ref)`, where `benchmark_ref` is the `(market_snapshot_id, market_quote_id)` pair including nulls. Distinct targets, grading versions, forecasts and benchmarks can never collapse.
- Content: `side`, `result`, `profit_units` as published source-precision strings. Never recomputed.
- Identical copies across releases are one event with several evidence entries. Differing content under one key is a `conflict` or a correction (below), and both originals stay.
- A grade that cannot be tied to exactly one forecast is kept with `forecast_id` null and a counted cause; its key then uses `(release_id or run_id)` in place of `forecast_id`. No forecast is chosen arbitrarily.
- Bundle `grades.parquet` carries no stored grading version. It is evidence for a matching release grade, or a separate `RECONSTRUCTED` observation; no version is invented.

## Ordering and corrections

`season_release_history` is held, and `season_releases.activated_at` is overwritten by a rollback, so neither gives a full activation order.

- **Replay order (determinism only):** source family, then `season`, `game_id`, `target`, then the version order below, then `release_id` or `run_id` or lake `version_id`.
- **Version order (semantic):** release family by `(active_week, created_at)`; legacy family by `ops.activation_history (activated_at, activation_id)`; lake family by `(as_of)`.
- A later value supersedes an earlier one as a `correction` (`source_corrected`) only when both are in the same family and environment, both are verified as published (release) or `validated` (lake), and the version order is strict.
- A tie, a missing order key or an unverified publication makes a `conflict`, not a correction. Chains stay linear; a second correction targets the chain head.

## Provenance and missing data

- Published means verified activation provenance, the same rule Track L applies to forecasts.
- Legacy 2025 replay grades are `RECONSTRUCTED` and not displayable. `cfbd_retrospective` grades keep that label.
- Every absent value has one reason: `not_completed`, `source_absent`, `ungraded_no_line`, `forecast_absent`, `identity_unmatched`, `held`. Nothing is filled.
- Coverage is reported separately for FBS-vs-FBS and FBS-vs-FCS, and for regular season and postseason.

## Scope and size

Order: 2025 and 2026 first, then 2015 to 2024 (lake outcomes only) one season at a time.

The ledger has 103,267,986 bytes free under the 160 MiB cap. A rough, unmeasured estimate for 2025 and 2026 is under 25 MB of ledger and under 40 MB of Neon. The G4a dry run measures both before G4b.

## Implementation outline

1. Offline: event types, identity, version-order and conflict logic, `OutcomeReadPolicy`, adapters, tests on synthetic data only.
2. `LedgerWriter.commit` already appends to an existing chain. The Track L command-line tool does not (it requires an empty ledger and a head of 6), so Track O needs its own append command pinned to the verified head `7e496654…9861`.
3. A draft of migration 0032 (current-result, conflict and coverage views) in `contracts/drafts/`. Whether it is needed is open until the disposable projection is measured.
4. Dry run into the scratchpad twice (byte-identical), then R2-only rebuild and restore.

Negative tests: held-source read, held-week row in a readable object, outcome key in another event type, unapproved column, cross-family conflict, tie in version order, double correction, recomputed grade, two targets or grading versions collapsing.

The ledger and projection design needs no other change. The projection is about 102 MB per branch; the [project review](../../planning/project-review-2026-12-22.md) prices Launch storage low enough that removing attestations or compressing payloads would not repay a schema version.

## Gates

| Gate | Authorizes | Does not authorize |
|---|---|---|
| **G4a** | Read-only reads of the sources and columns above (Production Neon as `cks_prod_pipeline`, archive-read bundles, lake-read datasets) into a private scratch dry run | R2 or Neon writes, metrics, held sources |
| **G4b** | Append of the reviewed events to the R2 ledger | Neon changes |
| Preview load | Migration 0032 and load on Preview | Production |
| Production | Migration 0032 and load, approved on their own | |

## Known limitations of the 0031 views

Migration 0031 wrote its result and grade views before the outcome events existed. Nothing outside the pipeline role can read them today. **They block any downstream use of outcome data.** See the [proposed resolution](step15-track-o-view-defects-proposal.md).

1. **Corrections:** `history.effective_events` applies a correction to every row sharing its event type and logical key, so conflicting originals under one key would all take the replacement.
2. **Conflicts:** `history.result` and `history.grade` list conflicting records as if each were current.
3. **Grade columns:** `history.grade` reads `method`, `benchmark_ref` and `result_event_id` from the payload. Grade events carry `grading_version`, `market_snapshot_id` and `market_quote_id` instead, so those three columns are empty and `history.grades_for()` returns no rows. The values are intact in `payload`.
4. **Missing views:** there is no per-game current result and no outcome coverage view.

The current data has no conflicts and no corrections, so limitations 1 and 2 have no effect yet.
