# Migration 0032 rehearsal (offline)

Counts and hashes only. No score, grade value or result was printed or recorded. No live database, R2 or network access. Full values are in [`rehearsal.json`](rehearsal.json).

## Method

1. A preserved private copy of the sequence-8 ledger was read without changes and verified against the pinned objects from committed evidence (39 objects, head `b2b88fd9…1dac`, 102,815 events), including a genesis replay.
2. A disposable socket-only PostgreSQL 14.25 database was rewound to `0031` and loaded through `HistoryProjector`. The projection hash equals the committed one (`a2974a96…b47c`).
3. `0032` (sha256 `7f8b2cd7…785f`) was applied through `apply_restricted`, the core the real targets use, with the reviewed ledger pin. A second call applied nothing.

## Results

| Check | Value |
|---|---|
| `history.result_record` rows | 2,386 |
| `history.game_result` rows | 1,263 |
| `history.grade_audit` rows | 8,862 |
| Grade audit rows with `side`, `result` and `profit_units` all non-null | 8,862 |
| Conflicted or corrected result and grade records | 0 |
| `history.outcome_conflict` rows | 0 |
| Grade audit rows as of manifest 6 (before outcomes) | 0 |
| One 2026 `grade_selection` (one release, one grading version) | 651 eligible rows, under 0.5 s |

## Unchanged objects

Row counts and digests were identical before and after `0032`.

| Object | Rows | Digest |
|---|---|---|
| `forecast` | 26,492 | `a69882de…d216` |
| `forecast_attestation` | 53,719 | `53d2c4c9…fed7` |
| `market_snapshot` | 9,775 | `0c579ea1…6710276` |
| `market_at` (100 sampled game-targets) | 74 | `abf5c9f6…2e43` |
| `coverage_matrix` | 13 | `148cf826…ad03` |

`market_at` was compared on an evenly spaced sample of 100 game-targets because each call scans the whole ledger. Its definition is also covered by the schema fingerprint.

## Found by the rehearsal

The first run exposed planner-chosen nested loops: `grade_selection` re-read the record set once per grade and did not finish in minutes. `0032` now sets `enable_nestloop = off` on the functions that join record sets; the count queries then took under 3 s together.

The existing `0031` `history.forecast` and `coverage_matrix` views take minutes each on the full ledger. `0032` does not change them.
