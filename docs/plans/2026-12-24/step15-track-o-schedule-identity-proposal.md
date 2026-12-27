# Step 1.5 Track O: identity-only approval request for 140 schedule entries

> **Executed (recorded 2026-12-27):** these 140 schedule identities were appended as ledger manifest 9. Step 1.5 closed 2026-12-26 ([certification](../2026-12-25/evidence/step15-0032/README.md#certification-at-sequence-9-step-15-closeout)). The request below is kept as the dated record.

Status (2026-12-24): **awaiting the owner's decision. Nothing has been read, built or written.**

## Gap

The ledger holds results for 140 games of 2025 with no `schedule_game` event, because Track L emitted schedule entries only for games with a forecast.

| Group | Games |
|---|---:|
| FBS-vs-FBS postseason | 46 |
| FBS-vs-FCS regular | 94 |

The IDs are the entries with `inventory_forecast: false` in `conf/history/g4a_population_v1.json`. Their season type is `UNKNOWN` in queries.

## Decision requested: identity reads and offline build

| Read | Scope | Columns |
|---|---|---|
| Preview `catalog.dataset_versions`, `fbs_involved_games` rows only (10 at the last read) | `history-read`, read only | `dataset, version_id, uri, content_sha, state, as_of` |
| The referenced 2025 lake objects, digest-checked, held keys refused | `lake-read` | `season, game_id, week, kickoff_utc, home_team, away_team, population, season_type, provider_week, neutral_site, home_id, away_id, home_classification, away_classification` |

This repeats the Track L source under amendment A4: Production's catalog registers no `fbs_involved_games` dataset. The dataset carries no score, line or forecast column. No 2026 object is opened.

Then, offline: build exactly 140 `schedule_game` events with the existing builder, restricted to the pinned IDs. Stop on a missing game or a season type or population that differs from the pinned list. Two builds must be byte-identical, followed by independent review.

The preserved Step 1.4 inventory is not proposed as the source: it lacks `provider_week` and team classifications and would give these entries different provenance from the other 794.

## Later, separately approved

- R2 append as manifest 9, with a command bound to the reviewed digests.
- Preview, then Production projection.

New logical keys only, so no existing event is corrected.
