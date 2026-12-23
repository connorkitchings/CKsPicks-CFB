# Track P dry run evidence (2026-12-23)

Redacted evidence from the read-only dry run of `scripts/ops/legacy_forecast_preservation.py` against Production Neon (restricted pipeline role, scope `legacy-forecast-read`). It holds counts, digests, sizes and key names only; no row values.

| File | Content |
|---|---|
| `discovery.json` | Column classification, JSONB key paths, the four counts per run group and season, named-group checks, relation sizes, Neon write counters before and after. |
| `manifest.json`, `manifest.json.sha256` | Export manifest (`legacy_forecast_manifest_v1`), identical in both runs. |
| `metadata.json` | Metadata blob: live DDL, queries, counts, policy. |
| `comparison.json` | Two exports compared byte for byte, file sizes, unchanged Neon counters. |
| `restore.json` | Restore into disposable PostgreSQL: re-exported digests equal the manifest digests and the recomputed counts equal the recorded counts. |

## Result

- Named groups confirmed: `TW-V2-2025` has 746 unique games and `v4-locked-test-replay-20260909b` has 762. The 714 + 32 split of `TW-V2-2025` is `unchecked` (no classification file was supplied).
- Physical rows: `prediction_runs` 272, `predictions` 3,632, `games` 1,177 in scope (of 1,182 in the table).
- Two exports are byte-identical; only the local receipt (timestamps, snapshot id) differs. Archive size is 1,967,577 bytes across four blobs plus the manifest files.
- Neon write counters and database size were unchanged across each run.
- Owner review (amendment A1) approved seven JSONB key paths found by discovery: `validation` keys `best_quote_selection_policy`, `display_only`, `freeze_coverage_complete`, `freeze_waiver`, `omitted_kicked_off_games`, and `input_dataset_refs` keys `[].entity`, `[].year`.
- The 2025 legacy groups report 0 targets because "target" requires both a non-null mean and a non-null standard deviation; the legacy rows do not carry both.
