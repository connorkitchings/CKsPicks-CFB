# Step 1.5 Track O: G4a dry-run evidence

Read-only dry run of 2026-12-24 from commit `c78b37b55a89a4da541d95d897a2fdf3fcec7a68`. Counts, sizes and digests only. No score, grade value or result distribution is recorded here. Decision page: [G4b request](../../step15-track-o-g4b-request.md).

| File | Holds |
|---|---|
| `determinism.json` | Two passes byte-identical: Neon rows, lake rows, proposed events, coverage and append plan |
| `neon-no-write.json` | Production size and write counters identical across all four snapshots |
| `population-check.json` | The pinned game list against the ledger's schedule identities |
| `neon-receipts.json` | Rows per source and filter |
| `lake-receipts.json`, `lake-pin-push-record.json` | The one lake object and the two server-side dates that precede the cutoff |
| `coverage.json` | Coverage by season, population and season type |
| `projection.json` | Disposable PostgreSQL: rebuild hashes, sizes, 0031 and draft 0032 view counts. Its `games` column includes held games |
| `plan.json` | The proposed R2 objects and new ledger head |

## Deviations during execution

1. The first pass ran from `ddee3ce2`. It read Neon but not the lake: the code required a Production `catalog.dataset_versions` row for the pinned 2025 version, and there is none. That requirement was an implementation addition, not part of the approval. It was narrowed (a contradicting row still blocks), re-reviewed, and both reported passes were run from `c78b37b5`. The first pass is superseded; its Neon output had the same digest.
2. The independent review failed `5ddefc3a` on one must-fix (coverage could report unverified publication or missing points as negative facts). All its findings were fixed before the first read.
3. The reviewer's identity-only count of rows excluded by a wrong release or run association was removed because it lacked a season filter. `identity_unmatched` is therefore not measured.
