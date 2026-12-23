# Step 1.4 A1 source checklist and output size estimate

Status as of the offline A1 implementation (2026-12-22, before any live access). Governs Sections 3 and 4 of [`game-coverage-inventory.md`](../game-coverage-inventory.md) under Amendment A1, item 10. Supported means code exists and is tested offline; nothing here claims a live read has succeeded. A live read that fails yields `NOT_VERIFIED` with a reason code, never `MISSING`.

| Source (Sections 3, 4) | Status | Per-game consequence |
|---|---|---|
| Archive bundles (10) and 2026 schedule universe | supported | Forecast, revision pin and model digest entries; class B verified by streamed hash through the lake reader |
| Silver `games` via `catalog.dataset_versions` (2015-2019, 2021-2025 universe) | supported (needs lake token) | Unresolvable ref or failed HEAD marks the season `universe_incomplete` and its identities `NOT_VERIFIED`; no reconciliation claim for that season |
| Silver `market_quotes`, `betting_lines` | supported (needs lake token) | Per-row line tag resolved through `catalog.source_captures` (registered capture provider and fetch time; `retained_prekickoff`, `cfbd_retrospective`, `provenance_unverified`); missing total column raises `market_total_column_missing` |
| CFP population (`web/src/data/cfp-2026.json` and pins) | unsupported | CFP membership stays unverified; the universe is not narrowed |
| Lake Bronze captures (`raw/games/year=YYYY`, capture digests) | unsupported | Capture-time evidence `NOT_VERIFIED` for every season |
| Silver `game_outcomes`, `source_reconciliation`, `byplay`, `drives`, `teams`, `venues` | unsupported | Outcome-blind by design for outcomes; the rest `NOT_VERIFIED` |
| `catalog.dataset_versions` schedule-revision history | partial | Current refs resolved; earlier schedule revisions `NOT_VERIFIED` |
| Neon release tables (excluding `season_release_history`, D5 held) | supported (needs Neon pipeline roles) | Role and read-only assertions run before any query |
| Neon legacy tables, `ops.activation_history` | partial | Per-table coverage confirmed in Phase 2 |
| `prospective_week_records` and freeze receipts | supported | Receipt fetched through the reader and verified against the real `v5_prospective_freeze_receipt_v1` format (checksum, key, identity fields, freeze before kickoff); game membership from the hash-verified prediction artifact; forecast manifest checked against run and model identity; Week 5 legacy attestation never class C |
| Committed prune JSON exports | digests only | No per-game rows |
| CSV export 2026-12-13 | supported | Local, archived |
| Archived research CSVs; local `artifacts/{preview,production,rebuild,research,backups}` | unsupported | Categories `NOT_VERIFIED`, never narrowed |
| `CFB_MODEL_DATA_ROOT` | uninspected | Unmounted; `NOT_VERIFIED` |
| Actions artifacts | metadata only | Name, size, created, expires, expired; per-game stays `NOT_VERIFIED` |
| E2 held keys (30 D3 objects) | supported | HEAD or List only; deny set pinned by SHA-256; every GET path refuses them |

## Output size estimate (A1 item 11)

Synthetic universe: 11 seasons x 900 games (9,900 games), 61,200 evidence entries (result, four market rows per game, one to three forecasts per game). No real data or raw output is stored.

| Measure | Value |
|---|---|
| Serialized inventory | 34.4 MiB (36,069,762 bytes) |
| Partition threshold (`--partition-bytes` default) | 8 MiB |
| Per-season partitioning triggers | yes (about 3 MiB per season) |

The live run will emit `game-coverage-inventory.season-YYYY.json` partitions, a core file and a digest manifest. Raw exports stay out of the repository.

Archive bucket snapshot (prefixes `season-releases/v1` and `serving-row-exports/v1`, before and after the run, every accessed archive object covered) is implemented in the CLI.
