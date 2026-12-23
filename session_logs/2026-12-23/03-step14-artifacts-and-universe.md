# Session: Step 1.4 Actions artifact preservation and universe correction

## TL;DR

- **Worked On:** Preserved the 23 expiring GitHub Actions artifacts of `weekly-season-update.yml` locally; fixed the coverage universe to use `fbs_involved_games`; reran the live read-only inventory twice; wrote a corrected report.
- **Outcome:** 67 runs listed, 23 artifacts downloaded as raw zips, every SHA-256 equals the API digest (contents not opened). Corrected universe: 9,711 games (`fbs_fbs` 7,792, `fbs_fcs` 1,144, `unresolved` 775). Two live runs byte-identical; lake, archive and Neon unchanged.
- **Plan Contract:** [`game-coverage-inventory.md`](../../docs/plans/2026-12-21/game-coverage-inventory.md), Amendment A1
- **Approval / Status:** Owner-approved 2026-12-23 with corrections (no repository-root data directory; unconfirmed population is `unresolved`; CFP flagged; originals kept alongside corrected evidence)
- **Blockers:** None for this step. 2026 `fbs_involved_games` has no resolvable ref; the 2026 CFP population is not ingested.
- **Next:** Owner reviews [`game-coverage-report-fbs-involved.md`](../../docs/plans/2026-12-21/game-coverage-report-fbs-involved.md); decides durable archival of the artifacts. Step 1.5 not started.

**tags:** ["step-1.4", "coverage-inventory", "actions-artifacts", "universe"]

## Details

- Local copies (gitignored, read-only): `artifacts/backups/actions-artifacts/weekly-season-update/2026-12-23/` (zips and `provenance.json`), `artifacts/backups/coverage-inventory/2026-12-23-run1-fbs-fbs-only/` and `.../2026-12-23-fbs-involved-run1/` (full partitions, SHA-256 verified against manifests).
- Code: `coverage_sources.py` (`lake_fbs_involved_universe`, `population_map`, bundle populations default to `unresolved`), `scripts/ops/inventory_game_coverage.py` (live universe from `fbs_involved_games`, per-run Actions listing, `population_unconfirmed`, CFP unverified flag).
- The first report and evidence stay unchanged and are marked superseded.
- `make check`: Python format and lint passed; the web lint step failed because `eslint` is not installed in this worktree (environment, not code).
