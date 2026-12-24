# Step 1.5 Track O: proposal for the 140 missing schedule entries

Status (2026-12-24): **proposal only.** Nothing here has been read, built or written.

## Gap

The ledger holds results for 140 games of 2025 that have no `schedule_game` event, because Track L emitted schedule entries only for games with a forecast.

| Group | Games |
|---|---:|
| FBS-vs-FBS postseason | 46 |
| FBS-vs-FCS regular | 94 |

The IDs are the entries with `inventory_forecast: false` in `conf/history/g4a_population_v1.json`. Until they are filled, queries report these games' season type as `UNKNOWN`, and the 46 postseason games cannot be separated from the regular season inside the ledger.

## Proposed reads (identity only)

| Source | Scope | Columns |
|---|---|---|
| Production `catalog.dataset_versions`, dataset `fbs_involved_games` | `history-read` | `dataset, version_id, uri, content_sha, state, as_of` |
| The referenced 2025 lake objects, digest-checked, held keys refused | `lake-read` | the existing identity allowlist: `season, game_id, week, kickoff_utc, home_team, away_team, population, season_type, provider_week, neutral_site, home_id, away_id, home_classification, away_classification` |

This is the source and reader Track L used for its schedule entries. The dataset has no score, line or forecast column. No 2026 object is needed.

The preserved Step 1.4 inventory could fill most fields without a read, but it is derived evidence, lacks `provider_week` and the home and away classifications, and would give these 140 entries a different provenance from the other 794. Not recommended.

## Build and append

1. Offline: build exactly 140 `schedule_game` events with the existing Track L builder, restricted to the pinned IDs. Any game not found, or any mismatch with the pinned season type or population, stops the run.
2. Independent review, two byte-identical builds, then a separate approval naming the objects and digests.
3. Append as one manifest (sequence 9) with a command bound to those digests.

Schedule entries are new logical keys, so no existing event is corrected or replaced.

## Gates needed

1. The identity reads and offline build.
2. The R2 append.
3. Neon projection, together with or after the outcome events.
