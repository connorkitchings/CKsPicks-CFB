# Session: N1d Step 1.3 Historical Release Disposition Register

## TL;DR

- **Worked On:** Recorded a disposition for every 2026 historical release: 27 runs and 42 release bindings.
- **Outcome:** Done. Counts reconcile: 14 archived and restored, 5 Neon-only preserved, 4 CSV export preserved, 19 metadata-only, and 1 unreleased run with no bindings.
- **Scope:** Committed evidence plus one read-only local re-hash of the CSV export. No Neon or R2 access, no writes, no pruning, no reconstruction, no V6 change, no deploy, no push.
- **Register:** `docs/plans/2026-12-20/n1d-release-disposition-register.md` (human-readable) and `docs/plans/2026-12-20/evidence/n1d-release-disposition-register.json` (machine-readable).
- **Next:** Step 1.4, the per-game coverage-inventory contract.

## Owner direction

Recorded as N1d owner decisions D5 to D9 in `docs/plans/2026-12-20/n1d-historical-backfill.md`: archived bundles are complete; the five Neon-only rows are preserved with no pruning and no reconstruction; the CSV exports are preserved as original evidence; metadata is preserved and bundle loss is not prediction loss; the unreleased bundle keeps its exclusion.

## Method

1. Re-hashed the local CSV export (read-only, local disk only) against the committed inventory.
2. Generated the register from the pinned inventory (`session_logs/2026-12-20/n1d-02-inventory-report.json`, SHA-256 `d5ff01cb…`), the two committed prune JSON exports, the CSV integrity output, and the Step 1.2 receipts and equivalence matrix (`n1d-04b-*`, `n1d-04c-*`).
3. Assigned disposition per binding, not per run, because two runs mix classes. The generator asserts the counts and that every release ID appears exactly once. For each archived binding it asserts the equivalence matrix row matches the receipt readback and the inventory digest.

## CSV re-hash result

`session_logs/2026-12-21/n1d-05-csv-export-integrity.json`: `52` of `52` CSV files match the committed SHA-256, size and data-row count (`278,414,281 B`). `prune.py`, `preflight.json` and `after.json` had no committed digest; their digests are recorded there as a new baseline.

## Summary matrix

| Binding disposition | Bindings |
|---|---:|
| Archived and restored | 14 |
| Neon-only, preserved | 5 |
| CSV export, preserved | 4 |
| Metadata-only | 19 |
| **Total** | **42** |

Runs: 27, of which 26 have bindings and `86927208` is unreleased. Two runs mix classes: `98cfabfd` (Production in Neon, Preview in the CSV) and `c660d8c8` (Production in the CSV, Preview metadata-only).

## Risks, ranked

1. The CSV export is a single local, gitignored copy and holds the only serving rows for 4 bindings.
2. Five Neon-only rows depend on Neon and on staying blocked from pruning.
3. Neon-retained `85c47f75` and `0b05a41b` have no independent serving snapshot beyond their R2 bundle (acceptable: archived).
4. The unreleased bundle and the ten local prepared directories are local-only; the ten are also in R2.
5. Scan gaps: no external data root mounted, and GitHub Actions artifacts not searched (retention expiry).

## Additional access needed, for separate review

- Read-only Neon, to confirm the 5 blocked rows plus 3 retained rows still match the 2026-12-20 readbacks.
- A mounted `CFB_MODEL_DATA_ROOT`, to search for prepared directories.
- Read-only `gh` access, to see whether weekly-workflow artifacts still exist.
- R2 write access with an owner decision, for a durable CSV copy.

## Step 1.4 readiness

Ready: the release universe is fixed and every binding's evidence source is known. Needed: a new contract for the per-game inventory across predictions, results, lines and grades, covering R2 bundles, the CSV export, `prospective_week_records`, published files and archived research CSVs. Access: read-only Neon and lake under that contract.
