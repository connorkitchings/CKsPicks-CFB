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

## Certification rehearsal

`history_certification.py --source ledger-dir` on the same read-only ledger copy: 29 seconds, two byte-identical builds, SQL reconciled with the replay. Report: [certification-seq8-offline.json](certification-seq8-offline.json), SHA-256 `f0559f2a258b0ec915994b2aba9dfd6e44876e39100c7e067fc31d3796c3449b` (counts and status labels only).

## Independent review

A separate reviewer read `6eed9dbd..11d0b8b9` against the contract: **no must-fix finding**. It compared `grade_selection` with an independent implementation on 60 synthetic ledgers at every as-of prefix (3,600 comparisons, all matching). Four should-fix findings:

| Finding | Disposition |
|---|---|
| Filling the reviewed manifest 9 spec would turn tests red mid-operation | Fixed in the tests |
| Preview's full grant check has never passed on the real database | Read-only probe added as the first Preview step |
| Without `--compare`, certification does not prove the sources agree | `--compare` required in the package |
| The CI database job might exceed 20 minutes | Timeout raised to 30 |

Not exercised anywhere: PostgreSQL 16 or 18, any live database or R2, and `read_projection` over the full ledger.

## Certification at sequence 9 (Step 1.5 closeout)

Run 2026-12-26 at commit `df516ded`, read only, against [`certification_pin_seq9_v1.json`](../../../../../conf/history/certification_pin_seq9_v1.json): head `410db44f…c670`, 102,955 events, content hash `5cdcd7cb…055a`. A downloaded ledger copy, R2, Preview and Production gave byte-identical reports, SHA-256 `6cd10299d279b5a53416e8057f216be06b79426df95f43855eb26fa2c73c6259` ([report](certification-seq9.json)). Each source built the report twice identically and reconciled it by SQL; the Preview and Production runs were compared against the R2 report.

The ledger holds 1,717 `schedule_game`, 2,386 `result_recorded` and 8,862 `grade_recorded` events. The 2025 schedule is complete for the registered population: 762 FBS-vs-FBS regular, 126 FBS-vs-FCS regular and 46 postseason games (934).

### Coverage and limitations

Schedule completeness does not imply that any other axis is complete. Games are `recorded of total`; targets are game-targets (spread and total, two per game). Anything without ledger evidence is `NOT_VERIFIED`.

| Axis | 2025 FBS vs FBS regular | 2025 FBS vs FCS regular | 2025 postseason | 2026 FBS vs FBS, Weeks 0 to 6 |
|---|---|---|---|---|
| Schedule (games) | 762 of 762 | 126 of 126 | 46 of 46 | 329 of 329 |
| Forecast (games) | 762 of 762 | 32 of 126 | 0 of 46 | 329 of 329 |
| Market lineage (targets) | 1,524 of 1,524 | 0 of 252 | 0 of 92 | 658 of 658 |
| Result (games, source families agree) | 762 of 762 | 126 of 126 | 46 of 46 | 329 of 329 |
| Published grade (targets) | 1,524 of 1,524 | 60 of 252 | 0 of 92 | 657 of 658 |
| Original publication (targets) | 0 of 1,524 | 0 of 252 | 0 of 92 | 658 of 658 |

| Forecast versions by status | 2025 FBS vs FBS | 2025 FBS vs FCS | 2026 Weeks 0 to 6 |
|---|---|---|---|
| Versions | 4,474 | 64 | 13,140 |
| Publication | 4,474 `RECONSTRUCTED` | 64 `RECONSTRUCTED` | 3,948 `ORIGINAL_PUBLISHED`, 3,928 `RECONSTRUCTED`, 6,580 `NOT_VERIFIED` |
| Reproducibility | 4,474 `NOT_VERIFIED` | 64 `NOT_VERIFIED` | 6,580 `VERIFIED_EQUIVALENT_COPY`, 6,560 `NOT_VERIFIED` |
| Prospective | 4,474 `RECONSTRUCTED` | 64 `RECONSTRUCTED` | 3,928 `RECONSTRUCTED`, 9,212 `NOT_VERIFIED` |

- A version can carry more than one publication status, so the 2026 publication counts sum to more than the version count.
- No ledger evidence can show that a forecast was made prospectively, so no forecast is certified as prospective.
- The report's `reproducibility.game_targets_with_original_published` field is zero by construction (no reproducibility status is `ORIGINAL_PUBLISHED`) and says nothing about coverage.
- No result or grade conflicts and no corrections are recorded.

Out of scope, not certified and not counted as missing:

- 446 games from 2026 Weeks 7 to 15 are `HELD`; only their schedule identities are recorded.
- 8 CFP identities are `NOT_VERIFIED`.
- 2026 FBS vs FCS has no registered denominator.
- 2015 to 2024 outcomes are not in the ledger.
- Unread sources (release bundles, serving CSV export, 2026 lake outcomes, 19 lake versions) stay `NOT_VERIFIED`.
