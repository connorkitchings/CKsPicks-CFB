# Neon release prune and EPA fumble policy approval (2026-12-13)

## Outcome
Both Neon branches were pruned from 5 releases to 3 and compacted: Production `pg_database_size` went from 525.4 MB to 334.6 MB and Preview from 549.6 MB to 355.9 MB. `/api/health` reports the same Production release before and after (`production-season-2026-82cd9df485bdbb2333cfff20`, Week 15, 1 of 1 game predicted and lined) and the home page returns 200. The owner approved the EPA fumble coverage rule; it is not yet implemented.

## Owner decisions
- Fumble coverage: the text type rule and the rest of the [proposal](../../docs/plans/2026-12-09/cfbfastr-epa-adoption.md#fumble-coverage-policy) are approved, including moving rollback check (a) to Production.
- Storage: the proposed gate amendment was not accepted. Prune to 3 releases instead ([decision](../../docs/decisions/decision_log.md)).
- The owner expected fumbles to carry negative EPA. Lost fumbles do (593 plays, mean -4.27, 97% negative). Kept fumbles follow the result. Details and the one material exception are in the contract.

## Prune
No weekly workflow run was queued or in progress before either branch was written. Preview ran first as `cks_preview_migrator`, then Production as the owner login. The script (`prune.py`, kept with the exports) did:

1. **Preflight and export.** Release list matched the approved table. Every row to be deleted was written to CSV under the gitignored `artifacts/season/2026/prune-2026-12-13/<env>/` (269 MB for both, local only), and each file's row count matched the database.
2. **One transaction.** Disable the non-internal triggers (27 on Preview, including the two migration 0030 tables; 25 on Production), delete, re-enable, and assert 3 releases, one active with the expected ID, all triggers enabled, no rows left for deleted releases, kept-release row counts unchanged and 2 history rows.
3. **Compaction.** Plain `VACUUM`, then `VACUUM (FULL, ANALYZE)` table by table, smallest first, with `lock_timeout = '10s'`.
4. **Verify.** The same assertions again, and a trial `DELETE FROM season_releases`, rolled back, was rejected with "season releases are retained".

| Branch | Kept | Deleted | Projection rows deleted |
|---|---|---|---:|
| Preview | `0b05a41b` (active), `82cd9df4`, `49d16064` | `98cfabfd`, `8b2ab3d1` | 268,870 |
| Production | `82cd9df4` (active), `49d16064` (rollback target), `98cfabfd` | `8b2ab3d1`, `c660d8c8` | 257,165 |

## Deleted release and history rows
| Release | Week | Created (UTC) | Code SHA |
|---|---:|---|---|
| `preview-season-2026-8b2ab3d126ef52601889f5c6` | 13 | 2026-11-23 17:14:25 | `5b591724` |
| `preview-season-2026-98cfabfdcd828de9679efb38` | 14 | 2026-11-29 20:14:37 | `6412d5cb` |
| `production-season-2026-c660d8c85fe38e80917b6c74` | 13 | 2026-11-22 17:21:04 | `e14cd824` |
| `production-season-2026-8b2ab3d126ef52601889f5c6` | 13 | 2026-11-23 17:15:24 | `5b591724` |

| History row | Environment | From | To | Created (UTC) |
|---:|---|---|---|---|
| 22 | preview | `8b2ab3d1` | `98cfabfd` | 2026-11-29 20:14:37 |
| 23 | preview | `98cfabfd` | `49d16064` | 2026-12-06 23:30:38 |
| 14 | production | `c660d8c8` | `8b2ab3d1` | 2026-11-23 17:15:24 |
| 15 | production | `8b2ab3d1` | `98cfabfd` | 2026-11-29 20:15:50 |

## Per-table rows deleted and sizes
Sizes are MB, tables plus indexes, before the delete and after compaction.

| Table | Preview rows deleted | Preview MB | Production rows deleted | Production MB |
|---|---:|---|---:|---|
| `season_release_game_results` | 1,459 | 0.9 to 0.5 | 1,390 | 1.0 to 0.5 |
| `season_release_game_venues` | 1,542 | 1.0 to 0.6 | 1,536 | 1.0 to 0.6 |
| `season_release_games` | 1,542 | 1.6 to 0.9 | 1,536 | 1.6 to 0.9 |
| `season_release_history` | 2 | 0.0 to 0.0 | 2 | 0.0 to 0.0 |
| `season_release_market_quotes` | 8,399 | 11.1 to 5.8 | 7,766 | 11.4 to 6.1 |
| `season_release_market_snapshot_quotes` | 16,762 | 17.5 to 9.0 | 15,497 | 17.5 to 9.3 |
| `season_release_market_snapshots` | 3,072 | 4.8 to 2.6 | 3,044 | 4.8 to 2.7 |
| `season_release_matchup_data_publications` | 2 | 0.0 to 0.0 | 2 | 0.0 to 0.0 |
| `season_release_prediction_grades` | 2,916 | 3.5 to 2.0 | 2,778 | 3.5 to 2.0 |
| `season_release_prediction_market_selections` | 3,072 | 3.6 to 2.0 | 3,044 | 3.7 to 2.0 |
| `season_release_predictions` | 1,537 | 2.2 to 1.2 | 1,528 | 2.2 to 1.2 |
| `season_release_site_week_selections` | 29 | 0.1 to 0.0 | 28 | 0.1 to 0.0 |
| `season_release_system_stats` | 2 | 0.0 to 0.0 | 2 | 0.0 to 0.0 |
| `season_release_team_adjusted_epa` | 6,344 | 4.3 to 2.1 | 6,068 | 5.5 to 3.1 |
| `season_release_team_epa_snapshots` | 0 | 5.9 to 5.9 | — | not present |
| `season_release_team_game_epa` | 0 | 0.6 to 0.6 | — | not present |
| `season_release_team_game_measurements` | 46,688 | 73.7 to 41.0 | 44,480 | 77.1 to 44.5 |
| `season_release_team_game_stats` | 2,918 | 2.6 to 1.4 | 2,780 | 2.5 to 1.4 |
| `season_release_team_game_yardage` | 2,918 | 2.2 to 1.2 | 2,780 | 2.1 to 1.1 |
| `season_release_team_possession_adjusted` | 13,310 | 15.9 to 8.8 | 12,758 | 17.3 to 10.1 |
| `season_release_team_possession_stats` | 40,704 | 70.4 to 40.4 | 39,048 | 73.9 to 44.1 |
| `season_release_team_rating_components` | 15,456 | 60.8 to 37.3 | 14,904 | 58.5 to 36.0 |
| `season_release_team_resume` | 4,002 | 5.7 to 3.2 | 3,864 | 5.6 to 3.1 |
| `season_release_team_season_roster` | 276 | 0.2 to 0.1 | 276 | 0.2 to 0.1 |
| `season_release_team_season_stats` | 88,192 | 156.6 to 89.5 | 84,604 | 163.2 to 97.3 |
| `season_release_v5_rating_snapshots` | 7,728 | 10.9 to 6.3 | 7,452 | 10.8 to 6.1 |
| `season_releases` | 2 | 0.1 to 0.1 | 2 | 0.1 to 0.1 |

## Fumble analysis additions
`scripts/analysis/epa_fumble_coverage.py` now reports EPA signs and splits the restored possessions by whether the row's text mentions a fumble, and stops unless the split adds up. It reran against the Preview candidate `season-2026-0b05a41b44b750330074c196`; every earlier number is identical. The split uses possession ledger possessions, so restored drives with a real fumble are -0.05 mean EPA, not the -0.12 quoted in the session's planning from provider drive IDs.

## Not done
Implementing the fumble rule, building the second EPA candidate, the Preview re-rehearsal, merging PR #40 and pushing `dev`.

## Next
Implement the rule and follow the contract's re-rehearsal steps. Measure the new Preview storage baseline first, once Neon's `logical_size` shows the prune.
