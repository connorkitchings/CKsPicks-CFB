# Session: N1d Phase 3 Read-Only Canonical Backfill Dry Run

## TL;DR

- **Worked On:** Recorded the permanent canonical Bucket Lock configuration ([`n1d-03-retention-configuration.md`](../2026-12-20/n1d-03-retention-configuration.md)), verified canonical emptiness and pinned inventory integrity, executed the strictly read-only Phase 3 canonical backfill dry run (`scripts/ops/backfill_r2_archive.py --dry-run`) across all 10 eligible 2026 bundles using `CFB_R2_ARCHIVE_READ_*` only, and verified `64 MiB` single-part compliance, exact object counts, deduped storage consumption, release bindings, exclusions, and pilot readiness.
- **Outcome:** Dry run **passed (`exit code 0`, `88.63s`, `overall_passed=true`, `dry_run=true`, `writer_metrics=null`, `24` read-only `HeadObject` calls, `0` writes)**. All `10/10` eligible bundles (`187/187` artifact slots) revalidated cleanly against pinned inventory `d5ff01cb...`, every artifact complies with the `64 MiB` single-part canonical cap (max `7,328,782 B` / `6.989 MiB`, **`9.16x` headroom**), and canonical R2 remains empty (`0` objects, `0` incomplete multipart uploads bucket-wide).
- **Plan Contract:** [`docs/plans/2026-12-20/n1d-historical-backfill.md`](../../docs/plans/2026-12-20/n1d-historical-backfill.md)
- **Dry-Run Receipt:** [`session_logs/2026-12-21/n1d-04a-canonical-backfill-dryrun-receipt.json`](n1d-04a-canonical-backfill-dryrun-receipt.json) (`sha256=7246ff8ac706d62aed95646604322f86d8fd97c74eb413c0a12f7c7e9f6c225d`, secret-scanned clean)
- **Approval / Status:** Phase 2 `Complete`; Phase 3 read-only `--dry-run` `Complete`; Phase 3 live canonical writes (`--confirm-canonical-backfill`) remain **separately gated** pending explicit owner authorization.
- **Blockers:** `None`
- **Next:** Owner authorizes Phase 3 pilot backfill (`--confirm-canonical-backfill --run-id season-2026-85c47f754f2351405181a679`), followed by the remaining 9 eligible bundles and idempotent rerun check.

**tags:** ["infrastructure", "archive", "r2", "backfill", "dry-run", "n1d"]

## Pre-Flight & Dry-Run Execution Evidence

- **Credential isolation:** Subprocess environment contained strictly `CFB_R2_ARCHIVE_READ_*` (plus lake bucket denylist names); `CFB_R2_ARCHIVE_WRITE_*`, `DATABASE_URL`, `PREVIEW_DATABASE_URL`, and `CFBD_API_KEY` were omitted completely.
- **Canonical archive pre-flight:** `CANONICAL_EMPTY: True`, `INCOMPLETE_MULTIPARTS`: `0` bucket-wide (`0` canonical, `0` `rehearsal/`, `0` `rehearsal-locked/`).
- **Pinned inventory verification:** `session_logs/2026-12-20/n1d-02-inventory-report.json` SHA-256 verified verbatim (`d5ff01cbb983a397d12d41b015cd65d2ba36b8893e2aed5135d2fb40507aa00c`).
- **Dry-run outcome:** `exit code 0`, `durations_ms.total_ms = 88,633.31` (`88.63s`), `overall_passed = true`, `dry_run = true`, `writer_metrics = null`, `reader_metrics.requests_by_operation = {"HeadObject": 24}` (`10` archive-manifest HEADs + `14` release-binding HEADs), `processed_runs_count = 10` (`10/10` `dry_run_validated = true`, `already_archived = false`, all `14/14` bindings `false`), `peak_temp_staging_bytes = {"reader": 0, "writer": 0}`.
- **Secret & path scan:** `DRY_RUN_SCAN_CLEAN: True` (zero `.env` secrets, account IDs, `/Users/`, `/Volumes/`, or URLs).

## Expected Canonical Backfill Footprint (Exact Measured Values)

| Metric | Pilot (`85c47f75` only) | Full 10-Bundle Batch |
|---|---:|---:|
| Eligible bundles | `1` (Tier 1 live active `resume_v2`) | `10` (`2` Tier 1 live + `8` Tier 2 pruned) |
| Total artifact slots | `19` | `187` |
| Unique compressed blobs (`blobs/sha256/...`) | `19` | **`118`** (`69` deduped cross-bundle slot reuses) |
| Exact deduped blob storage | **`11,886,158 B` (`11.34 MiB`)** (from `99.79 MB` raw) | **`46,551,161 B` (`44.39 MiB` / `46.55 MB`)** (from `542.84 MiB` raw; `12.2x` reduction) |
| Metadata objects (`manifests` + `scientific-identity` + `registrations` + `bindings`) | **`5`** (`1` + `1` + `1` + `2`) | **`44`** (`10` + `10` + `10` + `14`) |
| **Total canonical R2 objects written** | **`24`** | **`162`** |
| **Release bindings (`releases/<env>/<release_id>/binding.json`)** | **`2`** (`preview` + `production`) | **`14`** (`10` preview + `4` production) |
| Max single compressed blob vs. `64 MiB` cap | `7,326,405 B` (`6.987 MiB`, `9.16x` headroom) | `7,328,782 B` (`6.989 MiB`, **`9.16x` headroom**) |
| Multipart uploads initiated | **`0`** (structurally prohibited) | **`0`** (structurally prohibited) |

## Exclusions Confirmed (`17` of `27` Historical 2026 Runs Excluded)

- `1` `COMPLETE_PREPARED_UNRELEASED_LOCAL` (`season-2026-8692720892f1aed5f7248573`, excluded by D3 default).
- `3` `NEON_ONLY_MISSING_PREPARED` (`98cfabfd` W14 Prod, `49d16064` W15 Prev+Prod, `82cd9df4` W15 Prev+Prod — `5` live Neon rows remain protected `NEON_PRUNE_BLOCKED`, zero fabrication).
- `2` `PRUNED_WITH_CSV_ROW_EXPORT` (`8b2ab3d1`, `c660d8c8` — local CSV only, non-`N1a`).
- `11` `PRUNED_METADATA_ONLY_IRRECOVERABLE` (`06917363`, `0a435fd6`, `3921681d`, `5d50a63e`, `923f3c7b`, `99c518e3`, `aca7b33d`, `b7bc98eb`, `ba909ab9`, `d842113f`, `dfa7cc99`).

## Pilot Readiness Assessment (`season-2026-85c47f754f2351405181a679`)

**READY.** Active Week 15 `resume_v2` bundle `bundle-2026-e0333469ec316215afa9f3d1791fc9ef` passed dry-run validation (`working_tree` score exceptions verified, `19/19` blobs `<= 6.987 MiB`, `2` live Neon-verified bindings `preview` + `production` with pinned live Neon `readback_sha256 = 256538df673c42e9f6d5b7103cd8abc4dc87a7e8f835c9a1fff5cfed79fb5d14`). Executing the 1-bundle pilot first will prove real-world canonical write + Indefinite Bucket Lock + independent R2 readback + disposable PG restoration (including Production activation with disposable read-only Preview proof) + exact live Neon readback equivalence + `0`-orphan audit before committing the remaining 9 bundles.

## Files Modified

- `session_logs/2026-12-20/n1d-03-retention-configuration.md` — Recorded permanent Indefinite Bucket Lock configuration and Phase 2 closure.
- `session_logs/2026-12-21/n1d-04a-canonical-backfill-dryrun-receipt.json` — Secret-scanned Phase 3 read-only dry-run receipt (`sha256=7246ff8a...`).
- `session_logs/2026-12-21/n1d-04a-canonical-backfill-dryrun.md` — This dry-run session log.
- `docs/plans/2026-12-20/n1d-historical-backfill.md` — Marked Phase 2 complete and recorded Phase 3 dry-run pass.

## Validation

- [x] Read-only canonical R2 pre-flight (`CANONICAL_EMPTY: True`, `0` incomplete multiparts bucket-wide)
- [x] Pinned Phase 1 inventory SHA-256 verification (`d5ff01cbb983a397d12d41b015cd65d2ba36b8893e2aed5135d2fb40507aa00c`)
- [x] `scripts/ops/backfill_r2_archive.py --dry-run` (`exit code 0`, `10/10` validated, `writer_metrics=null`, `HeadObject=24`, `0` writes)
- [x] `187/187` artifact slots verified `<= 64 MiB` (`max=7,328,782 B` / `6.989 MiB`, `9.16x` headroom)
- [x] Automated secret & path scan (`DRY_RUN_SCAN_CLEAN: True`)
- [x] `mkdocs build --strict` and `git diff --check`
