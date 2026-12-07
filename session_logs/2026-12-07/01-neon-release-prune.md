# Neon release prune on both branches (2026-12-07)

## Outcome
Production and Preview were each pruned to 3 releases and compacted. Production went from 1000.4 MB to 307.6 MB (`pg_database_size`) and Preview from 884.9 MB to 350.5 MB. The failed Week 14 to 15 close then succeeded: owner-dispatched run `47844235157` (`--ref dev -f mode=close-week`) resumed at prepare (529s) and ran `release production` (79s). Preview already held the candidate, so it was not released again, and the log has no `DiskFull`. `/api/health` reports `production-season-2026-49d16064f84b0cc09959518c`, Week 15, 1 of 1 game predicted and lined, data as of 2026-12-06T23:20:56Z.

## Why
The close failed three times (runs `47676415804`, `47715101014` and `47744699305`) at `release production` with `psycopg.errors.DiskFull: ... project size limit (1024 MB)`. Neon project `red-cloud-34959964` (Free plan, 1024 MB per branch) has two branches: `production` (`br-winter-forest-atfe6qal`, logical size 1023.3 MB, 13 releases) and `preview-2026` (`br-noisy-cell-at4kpmbc`, 907.9 MB, 10 releases). Table files were 85 to 95% live tuples, so rows had to be deleted before compaction could free space.

## Owner decisions
- Keep 3 releases per branch. Production keeps `98cfabfd` (active), `8b2ab3d1` (rollback target) and `c660d8c8`, and deletes `d0272a48`, `b7bc98eb`, `2cdf8916`, `12515832`, `ba909ab9`, `923f3c7b`, `3921681d`, `5d50a63e` (rolled back), `0a435fd6` and `06917363`. Preview keeps `49d16064` (active), `98cfabfd` and `8b2ab3d1`, and deletes `3921681d`, `5d50a63e`, `aca7b33d`, `d842113f`, `0a435fd6`, `06917363` and `c660d8c8`. This lifts the 2026-11-22 freeze for this operation ([decision](../../docs/decisions/decision_log.md)).
- Compaction headroom margin, scaled: a table is rewritten only if headroom is at least its estimated compacted size + min(5 MB, max(estimated size, 0.1 MB)). Production started with 0.66 MB of headroom, so a flat 5 MB margin would have blocked every table.
- Live size proxy: the Neon API `logical_size` did not change for more than 30 minutes after compaction (its `updated_at` advanced but its value stayed at 993.0 MB). From the 4 largest Production tables on, used space = `pg_database_size` + 28 MB, the gap between the two readings measured at 14:02Z.

## Procedure
No weekly workflow run was in progress before either branch was written. Production ran as the owner login (`scripts/ops/with_production_owner_env.sh`), Preview as `cks_preview_migrator` (`scripts/ops/with_preview_env.sh`).

1. **Preflight (read-only).** Per-release row counts for the 24 projection tables, the 25 immutability triggers (all `tgenabled = 'O'`), the 25 foreign keys to `season_releases` (all `NOT DEFERRABLE`, `ON DELETE RESTRICT`, including `season_release_history.prior_release_id`), and sizes. Export: `session_logs/2026-12-07/01-neon-release-prune-export.json` (deleted `season_releases` and `season_release_history` rows, per-release counts for every release, and per-table sizes before the prune).
2. **Transaction 1.** `SET LOCAL lock_timeout = '10s'`; `ALTER TABLE ... DISABLE TRIGGER` for the 25 triggers; `DELETE FROM <projection table> WHERE release_id = ANY(<deleted>)` for the 24 projection tables; `DELETE FROM season_release_history WHERE release_id = ANY(<deleted>) OR prior_release_id = ANY(<deleted>)`; `DELETE FROM season_releases WHERE release_id = ANY(<deleted>)`; `SET CONSTRAINTS ALL IMMEDIATE`; `COMMIT`. History rows removed: 13 on Production and 7 on Preview, leaving 2 on each.
3. **Transaction 2.** `VACUUM pg_catalog.pg_trigger`. `cks_preview_migrator` lacks permission and it skipped on Preview, but the enable succeeded anyway. Then, in one `DO` block: `ENABLE TRIGGER` for all 25, and assertions of 3 releases, the expected active release and only one active release, 2 history rows, 25 of 25 triggers enabled, no rows left for deleted releases, and kept-release counts equal to preflight (69 checks). Every assertion passed. Triggers were off from 13:43 to 13:46Z on Production and about 14:10 to 14:12Z on Preview.
4. **Plain `VACUUM`** of the 26 `season_release*` tables. On Production this truncated trailing pages: `pg_database_size` went from 1000.4 to 965.0 MB, giving 31 MB of headroom.
5. **`VACUUM (FULL, ANALYZE)` cascade**, smallest table first, with `lock_timeout = '10s'` and a headroom check before each rewrite. Preview passed in one pass. Production stopped before `season_release_team_rating_components` because the Neon API value was stale, then finished with the live proxy. No check failed against the live size.

## Per-table sizes (MB, tables plus indexes; "before" is preflight, before the delete)
| Table | Production before | Production after | Preview before | Preview after |
|---|---|---|---|---|
| `season_release_policies` | 0.0 | 0.0 | 0.0 | 0.0 |
| `season_release_history` | 0.0 | 0.0 | 0.0 | 0.0 |
| `season_release_system_stats` | 0.0 | 0.0 | 0.0 | 0.0 |
| `season_release_matchup_data_publications` | 0.1 | 0.0 | 0.1 | 0.0 |
| `season_release_site_week_selections` | 0.1 | 0.0 | 0.1 | 0.0 |
| `season_releases` | 0.2 | 0.1 | 0.2 | 0.1 |
| `season_release_team_season_roster` | 0.5 | 0.1 | 0.4 | 0.1 |
| `season_release_game_results` | 2.1 | 0.5 | 1.6 | 0.5 |
| `season_release_game_venues` | 3.3 | 0.6 | 2.1 | 0.6 |
| `season_release_team_game_yardage` | 4.1 | 1.1 | 3.8 | 1.1 |
| `season_release_games` | 4.7 | 0.9 | 3.2 | 0.9 |
| `season_release_team_game_stats` | 4.8 | 1.3 | 4.5 | 1.4 |
| `season_release_predictions` | 4.9 | 1.2 | 4.0 | 1.2 |
| `season_release_prediction_grades` | 7.6 | 1.9 | 6.3 | 1.9 |
| `season_release_prediction_market_selections` | 8.8 | 2.0 | 6.8 | 2.0 |
| `season_release_team_adjusted_epa` | 10.4 | 2.8 | 9.8 | 3.0 |
| `season_release_team_resume` | 10.6 | 2.8 | 10.0 | 2.9 |
| `season_release_market_snapshots` | 11.1 | 2.6 | 8.5 | 2.6 |
| `season_release_v5_rating_snapshots` | 24.0 | 5.5 | 19.2 | 5.7 |
| `season_release_market_quotes` | 25.5 | 5.8 | 19.0 | 5.8 |
| `season_release_team_possession_adjusted` | 34.1 | 8.9 | 30.3 | 9.4 |
| `season_release_market_snapshot_quotes` | 38.1 | 8.7 | 30.7 | 9.0 |
| `season_release_team_rating_components` | 112.6 | 31.7 | 100.6 | 33.6 |
| `season_release_team_possession_stats` | 142.2 | 38.4 | 127.6 | 40.7 |
| `season_release_team_game_measurements` | 163.7 | 41.5 | 138.1 | 43.0 |
| `season_release_team_season_stats` | 326.0 | 87.6 | 265.4 | 92.5 |
| **Total** | **939.3** | **246.0** | **792.2** | **258.0** |

## Verification
| Check | Production | Preview |
|---|---|---|
| Triggers enabled | 25 of 25 | 25 of 25 |
| Releases | `c660d8c8`, `8b2ab3d1`, `98cfabfd` (active) | `8b2ab3d1`, `98cfabfd`, `49d16064` (active) |
| Kept-release row counts vs preflight | identical | identical |
| Rows left for deleted releases | 0 | 0 |
| Trial `DELETE FROM season_releases` (rolled back) | rejected: "season releases are retained" | rejected: "season releases are retained" |
| `pg_database_size` after | 307.6 MB | 350.5 MB |

After the close, Production serves `production-season-2026-49d16064f84b0cc09959518c`, which adds about 90 MB. The Neon console and `neonctl` sizes lag the database and should be read again later.

## Next
Growth is about 90 MB per close per branch, and one close remains (2026-12-13, final regular-season week), so neither branch nears 1024 MB this season. The supported prune tool remains in the offseason backlog.
