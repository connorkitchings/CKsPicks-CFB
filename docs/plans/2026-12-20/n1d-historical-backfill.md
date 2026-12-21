# N1d: Historical 2026 Release Inventory and Canonical Archive Backfill

- **Status:** In Progress — Phase 1 (offline tooling + read-only live 2026 inventory) complete; Phase 2 (Bucket Lock rehearsal, `64 MiB` single-part canonical safeguard, and permanent Indefinite Bucket Lock on `archives/season-releases/v1/`) complete; Phase 3 read-only `--dry-run` passed; Phase 3 live canonical backfill writes separately gated
- **Created:** 2026-12-20
- **Planner:** Sol
- **Approval source:** Owner approved D1–D4 as recommended in chat on 2026-12-20 (strict 3-phase independently authorized rollout, zero artifact fabrication, git-verified historical `score_reconciliation_exceptions.json` resolution, prefix-scoped permanent Indefinite Bucket Lock, and restricted read-only Neon inventory via existing pipeline Keychain wrappers).
- **Implementation log:** Planning log at `session_logs/2026-12-20/n1d-01-plan-historical-backfill.md`; Phase 1 log pending at `session_logs/2026-12-20/n1d-02-historical-2026-inventory.md` (+ `n1d-02-inventory-report.json`); Phase 2 pending at `session_logs/2026-12-20/n1d-03-retention-configuration.md` (+ `n1d-03-bucket-lock-rehearsal-receipt.json`); Phase 3 pending at `session_logs/2026-12-20/n1d-04-canonical-backfill.md` (+ `n1d-04-canonical-backfill-receipt.json`).
- **Commit policy:** Separate plan commit on stacked branch `infra/n1d-historical-backfill` (created off `1187ee68` inside `.worktrees/n1a-local-release-archive`, preserving `infra/n1a-local-release-archive` at `9acaa719`, `infra/n1b-r2-release-archive` at `e8766b88`, and `infra/n1c-disposable-pg-restore` at `1187ee68`) before implementation; commit each authorized phase locally on `infra/n1d-historical-backfill`. Do not merge into `dev` while concurrent V6 research is active; do not push. *Note 2026-12-21: superseded by the owner-approved [Step 1.1 integration contract](../2026-12-21/n1-archive-integration.md); N1a to N1d were merged into local `dev` as `5f76457f`, with the infra branches and worktree preserved. Still not pushed.*

## Goal and acceptance

Inventory every historical 2026 Preview and Production season release across live Neon branches, committed and local prior prune exports, local prepared artifact directories, and Cloudflare R2 evidence; classify each release honestly by recoverability and certification eligibility without fabricating missing artifacts or weakening `N1a`–`N1c` guarantees; verify bucket lifecycle rules and execute the deferred short-lived Bucket Lock `409` rehearsal ahead of permanent canonical retention configuration; and idempotently backfill all eligible complete prepared 2026 bundles into `cks-picks-cfb-archive` under `archives/season-releases/v1` with independent read-only R2 verification, disposable PostgreSQL restoration, and exact Neon readback equivalence.

`N1d` is the fourth bounded increment of the infrastructure `N1`/`N2` roadmap:

- `N1a`: Local archive construction, identity, verification, and recovery ([contract](../2026-12-19/n1a-local-release-archive.md), Implemented at `9acaa719`).
- `N1b`: Cloudflare R2 archive transport and immutable publication rehearsal ([contract](n1b-r2-release-archive-transport.md), Implemented at `e8766b88`, live synthetic rehearsal `13/13` checks passed).
- `N1c`: Isolated disposable PostgreSQL restoration and serving-state equivalence ([contract](n1c-disposable-pg-restore.md), Implemented at `1187ee68`, live synthetic rehearsal Scenario A `3/3` + Scenario B `14/14` checks passed).
- `N1d`: Historical 2026 release inventory and canonical archive backfill (this contract).
- `N1e`: Weekly automation archive integration (archives new prepared runs before ephemeral GitHub Actions runners exit).
- `N2`: Storage residency, retention, and supported Neon release pruning.

**Strict phased authorization model (zero premature writes):**

| Phase | Scope | Live Neon / R2 Mutation | Authorization Gate |
|---|---|---|---|
| **Phase 1A** | Offline inventory & backfill modules (`inventory.py`, `backfill.py`), CLIs (`inventory_2026_releases.py`, `backfill_r2_archive.py`), and offline unit/fake-R2/disposable-PG tests | **None** (100% offline + local socket-only PG) | Authorized (owner approved D1–D4 on 2026-12-20) |
| **Phase 1B** | Read-only 2026 historical inventory across live Preview/Production Neon (`default_transaction_read_only=on`), local prepared directories, prior prune exports, and read-only R2 inspection | **Read-only only** (ZERO writes to Neon, R2, or local artifacts) | Authorized (runs after Phase 1A tests pass) |
| **Phase 2** | R2 lifecycle rule verification + deferred 1-day Bucket Lock `409` rehearsal (`rehearsal-locked/n1b/<slug>`) + owner-applied permanent Indefinite Bucket Lock on `archives/season-releases/v1/` | Rehearsal-prefix write + owner Cloudflare retention policy config | **Separately gated** — requires owner review of Phase 1 report & explicit authorization |
| **Phase 3** | Idempotent canonical backfill of owner-approved eligible 2026 bundles into `archives/season-releases/v1`, independent R2 verification, disposable PG restoration, exact Neon/export readback equivalence, and orphan audit | Canonical R2 writes (`archives/season-releases/v1`) + read-only Neon readback checks only | **Separately gated** — requires Phase 1 inventory approval, Phase 2 permanent lock confirmation, & explicit owner authorization |

**Acceptance criteria:**

1. **Phase 1 (Read-Only Inventory — First Executable Milestone):**
   - Zero mutations to Neon, Cloudflare R2, local `artifacts/`, `dev`, other worktrees, `docs/status.md`, `docs/plans/index.md`, `mkdocs.yml`, `Makefile`, `pyproject.toml`, `contracts/`, or existing `N1a`–`N1c` invariants.
   - Inventory enumerates 100% of 2026 releases across: (a) live Preview & Production Neon (`season_releases`, `season_release_history`, `season_release_policies`, `pg_database_size`, per-table sizes), (b) committed prune exports (`session_logs/2026-11-15/04-preview-release-prune-export.json`, `session_logs/2026-12-07/01-neon-release-prune-export.json`), (c) local CSV prune exports (`artifacts/season/2026/prune-2026-12-13/<env>/`), (d) all local prepared directories (`artifacts/season/2026/**` + mounted `CFB_MODEL_DATA_ROOT` if present), and (e) read-only R2 inspection (`cks-picks-cfb-archive` canonical/rehearsal state + read-only lake/preview prefix check).
   - Every discovered `run_id` / `release_id` is assigned an exact deterministic class (`COMPLETE_PREPARED_NEON_RETAINED`, `COMPLETE_PREPARED_PREVIOUSLY_PRUNED`, `COMPLETE_PREPARED_UNRELEASED_LOCAL`, `NEON_ONLY_MISSING_PREPARED`, `PRUNED_WITH_CSV_ROW_EXPORT`, `PRUNED_METADATA_ONLY_IRRECOVERABLE`, or `PARTIAL_OR_INVALID_LOCAL_PREPARED`) with exact missing-evidence diagnostics, measured raw/estimated-compressed byte totals, and explicit `NEON_PRUNE_BLOCKED` flags on any non-archivable live Neon release.
   - Sanitized, secret-scanned JSON inventory report (`n1d-02-inventory-report.json`) and narrative log (`n1d-02-historical-2026-inventory.md`) committed locally on `infra/n1d-historical-backfill`; execution stops cleanly for owner review.
2. **Phase 2 (Retention & Bucket Lock Verification):**
   - Lifecycle rules on `cks-picks-cfb-archive` verified: 7-day `AbortIncompleteMultipartUpload` active and zero object-expiration/deletion rules covering `archives/season-releases/v1/`.
   - Deferred Bucket Lock `409` rehearsal passes via existing `scripts/ops/rehearse_r2_archive.py --confirm-rehearsal --locked-rehearsal-id <slug>` against a temporary 1-day lock rule on `rehearsal-locked/n1b/`, proving live `409 ObjectLockedByBucketPolicy` on single-part `PutObject` and `> 5 MiB` `CompleteMultipartUpload` plus confirmed `AbortMultipartUpload` cleanup.
   - Owner configures permanent **Indefinite Bucket Lock** on `cks-picks-cfb-archive` scoped strictly to prefix `archives/season-releases/v1/` and records non-secret rule evidence.
3. **Phase 3 (Idempotent Canonical Backfill & Equivalence Proof):**
   - Publishes **only** Phase 1 owner-approved `COMPLETE_PREPARED_*` bundles into `mode="canonical"` (`archives/season-releases/v1`) via unmodified `N1a`/`N1b` `create_prepared_archive(..., allow_uri_variant=False)` and `bind_release_to_bundle(...)`.
   - Never fabricates missing artifacts, never overwrites existing R2 objects, and fails closed on any Class A/B/C conflict, hash mismatch, or missing git-pinned `score_reconciliation_exceptions.json`.
   - Every published bundle and release binding passes: (a) independent read-only `R2ArchiveStoreReader` verification against a local-derived + Neon/export-pinned `TrustedArchiveAnchor`, (b) air-gapped `DisposablePgCluster` restoration via `restore_archive_bundle_to_disposable_pg()`, (c) exact `projection_checks` and `readback_sha256` match against live Neon (`verify_release_readback(..., require_read_only=True)`) or committed prune export, and (d) `audit_archive_orphans(reader)` reporting `0` orphaned blobs, `0` uncommitted manifests, `0` uncommitted runs, and `0` unparseable keys.
   - Re-running the backfill CLI on an already-backfilled set is 100% idempotent (zero new uploads, all bundles cleanly reused and re-verified).

## Baseline and constraints

- **Inspected baseline:** Commit `1187ee68` (`infra/n1c-disposable-pg-restore`) in isolated worktree `.worktrees/n1a-local-release-archive`. New stacked branch `infra/n1d-historical-backfill` created directly off `1187ee68`, preserving `infra/n1a-local-release-archive` (`9acaa719`), `infra/n1b-r2-release-archive` (`e8766b88`), and `infra/n1c-disposable-pg-restore` (`1187ee68`) untouched.
- **Parallel-agent isolation:** Root worktree (`dev`) and Claude's V6 research worktrees are untouched. Do not edit `docs/status.md`, `docs/plans/index.md`, `mkdocs.yml`, `Makefile`, `pyproject.toml`, `contracts/`, or production pipeline modules (`scripts/pipeline/run_season.py`, `scripts/ops/weekly_automation.py`).
- **Known historical 2026 context from repository evidence (`docs/status.md` + prior prune logs):**
  - ~24–25 distinct 2026 `run_id`s existed across 5 projection-set eras: `core_v1` (Week 7), `charts_v1` (Weeks 7–8), `charts_v2` (Week 8), pre-`0029` and post-`0029` `resume_v1` (Weeks 8–15), and `resume_v2` (Week 15 cfbfastR EPA).
  - Three historical manual Neon prunes occurred: `2026-11-15` (13 Preview releases, metadata-only JSON export), `2026-12-07` (10 Production + 7 Preview releases, metadata-only JSON export), and `2026-12-13` (2 Preview + 2 Production releases, 269 MB local-only CSV serving-row export in gitignored `artifacts/season/2026/prune-2026-12-13/<env>/`).
  - Live Neon currently holds ~4 releases per branch (`docs/status.md`, 2026-12-13): Production (`85c47f75` active `resume_v2`, `82cd9df4` rollback `resume_v1`, `49d16064`, `98cfabfd`) and Preview (`85c47f75` active `resume_v2`, `0b05a41b` `resume_v2`, `82cd9df4`, `49d16064`).
  - **GitHub Actions prepared-artifact gap:** `.github/workflows/weekly-season-update.yml` ran `run_season.py prepare` into ephemeral `ubuntu-latest` `artifacts/season/2026/preview/` and uploaded only `weekly-automation/` receipts (30-day retention), not prepared bundles. Releases built by unattended GitHub Actions (e.g., `3921681d`, `5d50a63e`, `0a435fd6`, `06917363`, `c660d8c8`, `8b2ab3d1`, `98cfabfd`, `49d16064`, `82cd9df4`) are expected to have no complete local prepared bundle unless also prepared/copied locally.
  - **In-place `score_reconciliation_exceptions.json` overwrite (`docs/status.md`):** `conf/season/2026/score_reconciliation_exceptions.json` was updated in place across Weeks 8–14 (8 commits in `git log`), so older prepared runs reference an earlier SHA-256 than the current working tree copy. Exact historical bytes remain recoverable from git history at `code_sha` (verified strictly by SHA-256 against the run's `revision-manifest.json`).
  - **Neon role permissions (`0025_season_releases.sql`):** `cks_web` cannot read `season_release_history` or `season_release_policies`, whereas `cks_pipeline` (`cks_preview_pipeline` / `cks_prod_pipeline`) has `SELECT` on `season_releases`, `season_release_history`, `season_release_policies`, `prediction_runs`, and every `season_release_*` table. Opening those existing Keychain pipeline URLs (`with_preview_env.sh` `PREVIEW_DATABASE_URL`, `with_production_pipeline_env.sh` `DATABASE_URL`) with server-enforced `options="-c default_transaction_read_only=on"` + `_server_read_only(cur)` gives complete read-only Neon visibility without touching the Production owner/migrator login.
- **No redesign of `N1a`–`N1c`:** Reuse `inspect_local_prepared_candidate()`, `create_prepared_archive()`, `bind_release_to_bundle()`, `build_local_candidate_anchor()`, `R2ArchiveConfig`, `R2ArchiveStoreReader`/`Writer`, `audit_archive_orphans()`, `DisposablePgCluster`, `restore_archive_bundle_to_disposable_pg()`, `season/release.py:verify_release_readback()`, and `scripts/ops/rehearse_r2_archive.py` directly.

### Architectural specifications

#### 1. Read-Only 2026 Inventory Engine (`src/cks_picks_cfb/season/archive/inventory.py` & `scripts/ops/inventory_2026_releases.py`)

- **Five read-only evidence collectors (zero writes anywhere):**
  1. **Live Neon collector (`collect_neon_release_inventory`):** Connects to Preview and/or Production strictly with `options="-c default_transaction_read_only=on"`, `conn.read_only = True`, and asserts `season_release._server_read_only(cur)` before issuing any query. Reads `season_releases`, `season_release_history`, `season_release_policies`, `pg_database_size(current_database())`, per-table sizes (`pg_total_relation_size`), and (when `--verify-live-readback` is set) runs `season_release.verify_release_readback(..., require_read_only=True)` on every retained release to confirm live Neon readback health and exact `readback_sha256`. Never persists database URLs or credentials.
  2. **Prior prune export collector (`collect_prune_export_inventory`):** Parses committed JSON exports (`session_logs/2026-11-15/04-preview-release-prune-export.json`, `session_logs/2026-12-07/01-neon-release-prune-export.json`) and scans local CSV prune exports (`artifacts/season/2026/prune-2026-12-13/<env>/`) recording file list, row counts, byte sizes, and SHA-256 digests without modifying any file.
  3. **Local prepared artifact collector (`collect_local_prepared_inventory`):** Scans configured local search roots (default: repository root `artifacts/season/2026/` plus optional `--extra-prepared-root`, e.g., mounted `CFB_MODEL_DATA_ROOT` if present) for candidate directories containing `run-manifest.json`. For each candidate:
     - Checks `revision-manifest.json` for `score_reconciliation_exceptions`: if present and the repo working tree file's SHA-256 does not match the pinned SHA-256, invokes `_resolve_git_pinned_exception_root(repo_root, code_sha, rel_uri, expected_sha256)` which searches `git show <code_sha>:<rel_uri>` (falling back to commit history of `<rel_uri>` only if SHA-256 matches **100% byte-for-byte**), materializing a temporary `0o700` `pinned_root` cleaned up in `finally:`. Zero fabrication; any SHA-256 mismatch fails closed.
     - Validates via `inspect_local_prepared_candidate(prep_dir, pinned_root=...)` (exact `N1a` inventory, `dir_fd`/`O_NOFOLLOW`, Parquet footer row counts, `season_verification_v2`, and `bundle_id` / `scientific_content_sha256` derivation).
     - Records raw total bytes, per-artifact raw sizes, estimated compressed bytes (via streaming gzip size measurement if `--measure-compression` is enabled, or bounded estimate), and deduplication overlap across candidate runs by `raw_sha256`.
     - Strips local machine path prefixes in the emitted receipt (reporting repo-relative or logical root labels only, never `/Users/...` or `/Volumes/...`).
  4. **Read-only R2 collector (`collect_r2_archive_inventory`):** Uses `R2ArchiveStoreReader` (`CFB_R2_ARCHIVE_READ_*` only) on `cks-picks-cfb-archive` to check `archives/season-releases/v1` (via `is_namespace_empty()` + `audit_archive_orphans()` if non-empty) and read-only `ListObjectsV2` summary of existing prefixes. Optionally runs a read-only `ListObjectsV2` check against `CFB_R2_PREVIEW_*` / `CFB_R2_*` for any prepared-run or manifest prefix evidence (strictly zero writes, zero lake-credential mixing with archive config).
  5. **Reconciler & deterministic classifier (`build_2026_release_inventory`):** Joins all sources by `(run_id)` and `(environment, release_id)`, checks cryptographic equality (`run_manifest_sha256`, `verification_sha256`, `projection_checks`, `projection_checks_sha256`) between local prepared candidates and Neon/prune records, and emits `HistoricalInventoryReport` (`schema_version="season_2026_inventory_v1"`).

#### 2. Exhaustive Release Classification & Certification Matrix

| Class | Condition | Recoverability & Missing Evidence | Canonical `N1d` Eligibility | `N2` Prune Guard |
|---|---|---|---|---|
| `COMPLETE_PREPARED_NEON_RETAINED` | Live in Preview and/or Production Neon + local prepared dir passes `inspect_local_prepared_candidate()` with exact `run_manifest_sha256`, `verification_sha256`, and `projection_checks` match to Neon | **Complete.** Zero missing evidence (git-verified `score_reconciliation_exceptions` pinned if needed). | **ELIGIBLE (Tier 1).** Full `N1a`/`N1b`/`N1c` certification + live Neon readback equivalence. | Eligible for `N2` only after Phase 3 receipt + `N1e`/`N2` closure |
| `COMPLETE_PREPARED_PREVIOUSLY_PRUNED` | Pruned from Neon (in `2026-11-15`, `2026-12-07`, or `2026-12-13` export) + local prepared dir passes `inspect_local_prepared_candidate()` with exact match to exported `season_releases` digests | **Complete.** Recoverable from local bundle; anchored against committed prune export digests. | **ELIGIBLE (Tier 2).** Full `N1a`/`N1b`/`N1c` certification + exported `projection_checks` equivalence. | Already pruned from Neon |
| `COMPLETE_PREPARED_UNRELEASED_LOCAL` | Valid local prepared dir passes `inspect_local_prepared_candidate()`, never staged/activated in Neon or prune exports | Complete local candidate; never released. | **EXCLUDED by default** (D3) so canonical archive contains released history only. | N/A |
| `NEON_ONLY_MISSING_PREPARED` | Retained in live Preview and/or Production Neon; no complete local prepared dir found | **Incomplete prepared lineage:** missing original `run-manifest.json`, `verification.json`, `correction-report.json`, and 12 Parquet frames. Live serving rows intact in Neon. | **INELIGIBLE** for `season_release_archive_v1` (no fabrication). | **`NEON_PRUNE_BLOCKED`** until separate retention decision |
| `PRUNED_WITH_CSV_ROW_EXPORT` | Pruned on `2026-12-13` with local CSV serving export (`artifacts/season/2026/prune-2026-12-13/<env>/`); no complete local prepared dir | **Serving CSV only:** missing original prepared Parquets, control JSONs, and raw `serving-projections.json`. | **INELIGIBLE** for `season_release_archive_v1` (no fabrication). | Already pruned from Neon |
| `PRUNED_METADATA_ONLY_IRRECOVERABLE` | Pruned on `2026-11-15` or `2026-12-07` with metadata-only JSON export; no local prepared dir and no serving export | **Metadata only:** all 18/19 artifacts and serving rows gone; re-preparing yields non-identical payload/manifest bytes (`weekly_automation.py:523`). | **INELIGIBLE** for `season_release_archive_v1`; preserved in `N1d` audit ledger only. | Already pruned from Neon |
| `PARTIAL_OR_INVALID_LOCAL_PREPARED` | Local dir exists for `run_id` but fails `inspect_local_prepared_candidate()`, git exception SHA-256 lookup, or Neon/export digest cross-check | Exact failure reason logged (`missing_files`, `checksum_mismatch`, `exception_sha_mismatch`, etc.). | **INELIGIBLE (Fail Closed).** Requires investigation before any backfill. | **`NEON_PRUNE_BLOCKED`** if still in Neon |

#### 3. Storage & Cost Model (Pre-Inventory Estimates — Replaced by Measured Bytes in Phase 1)

- **Observed Neon footprint (`session_logs/2026-11-15`, `2026-12-07`, `2026-12-13`):** ~75–90 MB/release per branch in PostgreSQL (tables + indexes); 269 MB raw CSV for 4 pruned releases (~67 MB/release raw CSV).
- **Observed R2 archive compression + dedup (`N1c` Task 5 Scenario B live receipt):** `920,046` raw bytes $\rightarrow$ `220,749` gzip bytes (4.17x) $\rightarrow$ `94,263` stored blob bytes across 8 eras (103 blob reuses, **~89.8% total reduction**).
- **Estimated real 2026 backfill & 2027 weekly growth:**
  - Single full-season prepared run: ~50–100 MB raw $\rightarrow$ ~8–18 MB gzip-compressed (`serving-projections.json` carries heavy repeated `source_versions` JSONB keys that compress ~6–10x).
  - Monday market-refresh incremental storage: ~3–8 MB stored (content-addressed dedup reuses ~10–12 unchanged football Parquet frames + `model_manifest`).
  - Historical 2026 backfill (assuming ~6–20 eligible local bundles): **~60–350 MB** stored in `cks-picks-cfb-archive`.
  - Anticipated 2027 weekly growth (~35–40 releases/season: ~16 closes + ~16 refreshes + revisions): **~0.35–0.75 GB/season** stored, ~1,000–1,500 Class A and ~3,000–5,000 Class B requests/season.
- **Cost framing:** Cloudflare R2 Free Tier (`10 GB-month`, `1M` Class A, `10M` Class B, `$0` egress) is **shared account-wide** across lake, preview, research, and archive buckets. Marginal pay-as-you-go cost if account storage exceeds 10 GB is **< $0.02/month per season** ($0.015/GB-month current; $0.0185/GB-month effective 2027-01-01 new / 2027-03-15 existing). Phase 1B will replace these estimates with exact measured raw/gzip/deduped bytes over the real local 2026 bundles.

#### 4. Deferred Bucket Lock Rehearsal, Lifecycle Verification, & Permanent Retention (Phase 2)

1. **Lifecycle policy check on `cks-picks-cfb-archive`:**
   - Verify active `AbortIncompleteMultipartUpload` rule (`7 days`) so SIGKILL-abandoned multipart staging parts cannot accumulate indefinitely.
   - Verify **zero** object-expiration or deletion rules apply to `archives/season-releases/v1/`.
2. **Short-lived Bucket Lock `409` rehearsal:**
   - Owner adds a temporary **1-day** Bucket Lock rule in Cloudflare R2 on prefix **`rehearsal-locked/n1b/`**.
   - Run existing `scripts/ops/rehearse_r2_archive.py --confirm-rehearsal --locked-rehearsal-id <slug> --receipt-out session_logs/2026-12-20/n1d-03-bucket-lock-rehearsal-receipt.json`.
   - Confirm `bucket_lock_409_experiment.passed == true` (live `409 ObjectLockedByBucketPolicy` on single-part `PutObject` and `> 5 MiB` `CompleteMultipartUpload` + `AbortMultipartUpload` cleanup confirmed).
3. **Permanent canonical retention rule:**
   - Only after the 1-day rehearsal passes, owner creates a permanent **Indefinite Bucket Lock** rule on `cks-picks-cfb-archive` scoped strictly to prefix **`archives/season-releases/v1/`** (preserving unlocked `rehearsal/` prefixes for future testing).
   - Record non-secret rule verification metadata in `session_logs/2026-12-20/n1d-03-retention-configuration.md` before authorizing Phase 3.

#### 5. Idempotent Canonical Backfill & Equivalence Verification (`src/cks_picks_cfb/season/archive/backfill.py` & `scripts/ops/backfill_r2_archive.py` — Phase 3)

- **Hard safety gates on `backfill_r2_archive.py`:**
  - Requires `--confirm-canonical-backfill`, `--inventory-report <path>`, `--inventory-sha256 <sha256>` (pinning the owner-approved Phase 1 report), and distinct `CFB_R2_ARCHIVE_READ_*` + `CFB_R2_ARCHIVE_WRITE_*` validated by `validate_reader_writer_pair()`.
  - Supports `--dry-run` (read-only plan validation without R2 writes) and `--run-id` subset filtering (for staged rollout, e.g., 1 pilot bundle first, then remaining eligible bundles).
  - Refuses any release whose inventory class is not in `{"COMPLETE_PREPARED_NEON_RETAINED", "COMPLETE_PREPARED_PREVIOUSLY_PRUNED"}` (unless owner explicitly overrides with a separate decision; `NEON_ONLY_MISSING_PREPARED`, `PRUNED_*`, and `PARTIAL_OR_INVALID_*` are **structurally un-overridable**).
- **Per-bundle backfill & certification pipeline:**
  1. Re-validate local prepared directory via `inspect_local_prepared_candidate()` (with git-pinned exception resolution if needed) and assert `bundle_id`, `run_manifest_sha256`, `verification_sha256`, `projection_payload_sha256`, and `projection_checks_sha256` match the pinned Phase 1 inventory report verbatim.
  2. Derive local `TrustedArchiveAnchor` via `build_local_candidate_anchor()` and cross-check against Neon/prune-export `run_manifest_sha256`, `verification_sha256`, and `projection_checks_sha256`.
  3. Publish once to `mode="canonical"` (`archives/season-releases/v1`) via `create_prepared_archive(prep_dir, writer, pinned_root=..., allow_uri_variant=False)` (idempotent reuse on retry; zero overwrites).
  4. For each verified `(environment, release_id)` proven in live Neon or committed prune export for this `run_id`, execute `bind_release_to_bundle(writer, environment=env, bundle_id=pub.bundle_id, anchor=local_anchor)` (idempotent post-publish byte+record readback).
  5. Open an independent fresh `R2ArchiveStoreReader` (`CFB_R2_ARCHIVE_READ_*` only) and verify `verify_archive_bundle(..., anchor=pinned_anchor, require_registered=True)` plus `resolve_release_binding(...)` for every bound environment.
  6. Restore into air-gapped socket-only `DisposablePgCluster` via `restore_archive_bundle_to_disposable_pg()` (for each bound environment; for `production` bindings, activates with real disposable read-only Preview proof!). Assert `equivalence.readback_sha256` and `projection_checks` match the live Neon read-only `verify_release_readback()` (for Tier 1 retained releases) or committed prune export (for Tier 2 pruned releases) **100% identically**.
- **Post-batch audit:** Run `audit_archive_orphans(reader)` on `archives/season-releases/v1` asserting `0` orphaned blobs, `0` uncommitted manifests, `0` uncommitted runs, `0` unparseable keys; emit secret-scanned JSON receipt (`n1d-04-canonical-backfill-receipt.json`) and verify zero leftover temp dirs.

#### 6. Failure Recovery, Audit Evidence, & Downstream `N1e`/`N2` Gates

- **Failure recovery:**
  - *Transient R2 / network failure mid-backfill:* `R2RetryPolicy` + 4-state ambiguous-write resolution handles retries; if a batch aborts mid-run, re-running `backfill_r2_archive.py` with the same pinned inventory safely reuses already-committed blobs/manifests/bindings (`reused_existing_manifest=True`) and finishes remaining eligible releases.
  - *Mismatch against live Neon or prune export:* Halts immediately (`ArchiveIntegrityError` / `ArchiveRestoreEquivalenceError`); never forces a binding or fabricates bytes.
  - *Unresolved ambiguous write (`ArchiveAmbiguousWriteError`):* Halts immediately, runs `audit_archive_orphans(reader)`, and reports exact key diagnostics for operator inspection before retry.
- **Downstream `N1e` readiness gate (Weekly Automation Archive Integration):**
  - Requires Phase 2 permanent Indefinite Bucket Lock live on `archives/season-releases/v1/` and Phase 3 canonical backfill verified on real 2026 bundles (proving real-size multi-MB multipart uploads, timings, and compression ratios).
  - `N1e` will hook `create_prepared_archive()` + `bind_release_to_bundle()` directly into `weekly_automation.py` before ephemeral GitHub Actions runners exit, permanently preventing future `NEON_ONLY_MISSING_PREPARED` releases.
- **Downstream `N2` readiness gate (Storage Residency, Retention, & Supported Neon Pruning):**
  - Requires `N1d` Phase 1–3 complete + `N1e` live in weekly automation + explicit owner disposition of every `NEON_ONLY_MISSING_PREPARED` release.
  - Every Neon release pruned under `N2` must either carry an independently verified `AUTHENTICATED` + `DISPOSABLE_PG_RESTORATION_VERIFIED` + `SERVING_STATE_READBACK_EQUIVALENT` canonical R2 receipt or an explicit owner retention waiver recorded in `docs/decisions/decision_log.md`.

## Ordered changes

### Task 1 (Phase 1A — Offline): Historical inventory & git-pinned exception resolver (`inventory.py`, `inventory_2026_releases.py`, `test_season_archive_inventory.py`)
- **Files:**
  - `[NEW]` `src/cks_picks_cfb/season/archive/inventory.py`
  - `[NEW]` `scripts/ops/inventory_2026_releases.py`
  - `[MODIFY]` `src/cks_picks_cfb/season/archive/__init__.py`
  - `[NEW]` `tests/test_season_archive_inventory.py`
- **Intended change:** Implement read-only Neon collector (strictly `default_transaction_read_only=on` + `_server_read_only(cur)`), committed/CSV prune export collector, local prepared artifact scanner with SHA-256-verified git-history `score_reconciliation_exceptions` lookup, read-only R2 archive status collector, 7-way deterministic release classifier, measured storage/dedup estimator, sanitized JSON/Markdown report generator (zero secrets, zero absolute `/Users/...` or `/Volumes/...` paths), and CLI `scripts/ops/inventory_2026_releases.py`.
- **Focused validation:** Unit + disposable-PG + `FakeR2Client` tests covering all 7 classification buckets, git-pinned historical exception lookup (exact match + tamper/missing refusal), server-enforced read-only Neon connection check (refusing writable connection), secret/path redaction, and dedup/storage math.

### Task 2 (Phase 1A — Offline): Idempotent canonical backfill engine & CLI (`backfill.py`, `backfill_r2_archive.py`, `test_season_archive_backfill.py`)
- **Files:**
  - `[NEW]` `src/cks_picks_cfb/season/archive/backfill.py`
  - `[NEW]` `scripts/ops/backfill_r2_archive.py`
  - `[MODIFY]` `src/cks_picks_cfb/season/archive/__init__.py`
  - `[NEW]` `tests/test_season_archive_backfill.py`
- **Intended change:** Implement inventory-pinned canonical backfill engine reusing `N1a`/`N1b`/`N1c` (`create_prepared_archive`, `bind_release_to_bundle`, independent `R2ArchiveStoreReader` verification, `restore_archive_bundle_to_disposable_pg`, live/exported readback equivalence comparison, `audit_archive_orphans`) and gated CLI `scripts/ops/backfill_r2_archive.py` (`--dry-run`, `--confirm-canonical-backfill`, `--inventory-report`, `--inventory-sha256`, `--run-id`).
- **Focused validation:** Offline `FakeR2Client` + `DisposablePgCluster` tests verifying Tier 1 (`COMPLETE_PREPARED_NEON_RETAINED`), Tier 2 (`COMPLETE_PREPARED_PREVIOUSLY_PRUNED`), hard refusal of `NEON_ONLY_MISSING_PREPARED` / `PRUNED_*` / `PARTIAL_OR_INVALID_*`, `--dry-run` zero-write proof, inventory SHA-256 tamper refusal, idempotent rerun reuse, mid-batch crash resume, and clean orphan audit.

### Task 3 (Phase 1B — Read-Only Live Execution): Execute 2026 Historical Inventory & Report
- **Preconditions:** Tasks 1–2 pass all offline validation gates (Ruff, contracts, quality registry, strict MkDocs, unit + disposable-PG suites).
- **Execution:** Run `scripts/ops/inventory_2026_releases.py` read-only against live Preview Neon (`with_preview_env.sh` `PREVIEW_DATABASE_URL`, server-enforced read-only), live Production Neon (`with_production_pipeline_env.sh` `DATABASE_URL`, server-enforced read-only), local `artifacts/season/2026/` (+ mounted `CFB_MODEL_DATA_ROOT` if present), committed prune exports, and read-only `CFB_R2_ARCHIVE_READ_*` on `cks-picks-cfb-archive`.
- **Deliverables:** Secret-scanned `session_logs/2026-12-20/n1d-02-inventory-report.json` and `session_logs/2026-12-20/n1d-02-historical-2026-inventory.md` committed locally on `infra/n1d-historical-backfill`. **STOP HERE FOR OWNER REVIEW.**

### Task 4 (Phase 2 — SEPARATELY GATED): Lifecycle Verification, Short-Lived Bucket Lock `409` Rehearsal, & Permanent Retention Setup
- **Preconditions:** Owner reviews Phase 1 inventory, verifies Cloudflare R2 lifecycle rules (`AbortIncompleteMultipartUpload` = 7 days; zero expiration rules on `archives/season-releases/v1/`), creates temporary 1-day Bucket Lock rule on `rehearsal-locked/n1b/`, and explicitly authorizes Phase 2.
- **Execution:** Run `scripts/ops/rehearse_r2_archive.py --confirm-rehearsal --locked-rehearsal-id <slug>` and commit secret-scanned `n1d-03-bucket-lock-rehearsal-receipt.json`. Upon pass, owner applies permanent Indefinite Bucket Lock on `archives/season-releases/v1/` and records rule evidence in `n1d-03-retention-configuration.md`. **STOP HERE FOR PHASE 3 AUTHORIZATION.**

### Task 5 (Phase 3 — SEPARATELY GATED): Canonical 2026 Backfill, Independent Verification, & Disposable PG/Neon Equivalence
- **Preconditions:** Phase 1 inventory approved + Phase 2 Bucket Lock rehearsal passed & permanent Indefinite Bucket Lock active on `archives/season-releases/v1/` + explicit owner authorization for canonical backfill.
- **Execution:** Run `scripts/ops/backfill_r2_archive.py --dry-run ...`, then `--confirm-canonical-backfill` (optionally 1 pilot bundle first, then remaining approved Tier 1 & Tier 2 eligible bundles), verify 100% independent R2 readback + disposable PG restoration + exact Neon/export equivalence + `0` orphans, secret-scan and commit `n1d-04-canonical-backfill-receipt.json` and `n1d-04-canonical-backfill.md`, and verify idempotence on a dry/repeat check.

## Validation

Required offline validation commands for Phase 1A in `.worktrees/n1a-local-release-archive` (on `infra/n1d-historical-backfill`):

1. `PYTHONPATH=src:. ../../.venv/bin/pytest -q tests/test_season_archive_local.py tests/test_season_archive_r2.py tests/test_season_archive_inventory.py tests/test_season_release.py`
2. `DATABASE_URL="" PREVIEW_DATABASE_URL="" TEST_DATABASE_URL="" CFBD_API_KEY="" PYTHONPATH=src:. ../../.venv/bin/pytest -q tests/test_season_archive_restore_pg.py tests/test_season_archive_backfill.py` (offline local socket-only Postgres; `0` skipped, `0` failed)
3. `../../.venv/bin/ruff check src/cks_picks_cfb/season/archive/ scripts/ops/inventory_2026_releases.py scripts/ops/backfill_r2_archive.py tests/test_season_archive_inventory.py tests/test_season_archive_backfill.py`
4. `../../.venv/bin/ruff format --check src/cks_picks_cfb/season/archive/ scripts/ops/inventory_2026_releases.py scripts/ops/backfill_r2_archive.py tests/test_season_archive_inventory.py tests/test_season_archive_backfill.py`
5. `PYTHONPATH=src:. ../../.venv/bin/python contracts/validation.py`
6. `PYTHONPATH=src:. ../../.venv/bin/python -m cks_picks_cfb.quality --verify-registry`
7. `../../.venv/bin/mkdocs build --strict -d /tmp/n1d-mkdocs-check && rm -rf /tmp/n1d-mkdocs-check`
8. `git diff --check` and automated secret/path scan on all emitted JSON receipts.

## Owner Decisions (Approved 2026-12-20)

- **D1 — Three-phase independently authorized rollout (Approved):** Phase 1 (Tasks 1–3: offline tooling + read-only 2026 live inventory) is authorized as the first executable milestone, stopping after the committed inventory report for review; Phase 2 (Bucket Lock rehearsal + permanent retention) and Phase 3 (canonical backfill writes) remain separately gated.
- **D2 — Strict no-fabrication policy for `NEON_ONLY_MISSING_PREPARED` & `PRUNED_WITH_CSV_ROW_EXPORT` (Approved):** Refuse to fabricate missing prepared artifacts or weaken `N1a` `EXACT_PREPARED_PRESERVATION`; mark all live Neon-only releases `NEON_PRUNE_BLOCKED` in the inventory and defer any serving-only export policy decision until Phase 1 reports exact counts and sizes.
- **D3 — Exclude unreleased local prepares & allow SHA-256-verified git-pinned `score_reconciliation_exceptions` lookup (Approved):** Exclude `COMPLETE_PREPARED_UNRELEASED_LOCAL` runs from canonical backfill by default; allow historical `score_reconciliation_exceptions.json` resolution via `git show <code_sha>:<uri>` strictly when SHA-256 matches `revision-manifest.json` verbatim (fail closed otherwise).
- **D4 — Prefix-scoped permanent Indefinite Bucket Lock & restricted read-only Neon inventory credentials (Approved):** Scope permanent Indefinite Bucket Lock strictly to `archives/season-releases/v1/` (not bucket-wide) alongside a 7-day `AbortIncompleteMultipartUpload` lifecycle rule; run Phase 1B read-only Neon inventory via existing restricted `cks_preview_pipeline` / `cks_prod_pipeline` Keychain wrappers with server-enforced `default_transaction_read_only=on` (no Production owner login).

## Handoff/amendments

- **Approval state:** Approved by owner on 2026-12-20 (D1–D4 approved as recommended; Phase 1 authorized; Phases 2 and 3 separately gated).
- **Phase 1 completion (2026-12-20, branch `infra/n1d-historical-backfill` off plan commit `5fe56ad8`):**
  - Implemented and offline-validated Tasks 1–2 (`inventory.py`, `backfill.py`, `scripts/ops/inventory_2026_releases.py`, `scripts/ops/backfill_r2_archive.py`, `tests/test_season_archive_inventory.py`, `tests/test_season_archive_backfill.py`): `136 passed` in pure unit suites, `26 passed, 0 skipped` in disposable-PostgreSQL suites, plus Ruff, contracts, quality registry, strict MkDocs, CLI help, and `git diff --check`.
  - Executed Task 3 read-only live 2026 inventory (`exit code 0`, `2m37s`, zero writes to Neon/R2/local disk, `4/4` Preview + `4/4` Production live Neon readback verified, `archives/season-releases/v1` confirmed empty): classified all `27` unique 2026 runs (`2` `COMPLETE_PREPARED_NEON_RETAINED`, `8` `COMPLETE_PREPARED_PREVIOUSLY_PRUNED`, `1` `COMPLETE_PREPARED_UNRELEASED_LOCAL`, `3` `NEON_ONLY_MISSING_PREPARED` covering `5` `NEON_PRUNE_BLOCKED` live rows, `2` `PRUNED_WITH_CSV_ROW_EXPORT`, `11` `PRUNED_METADATA_ONLY_IRRECOVERABLE`, `0` `PARTIAL_OR_INVALID_LOCAL_PREPARED`). Measured total for all `10` eligible bundles: `542.84 MB` raw $\rightarrow$ `53.00 MB` gzip (`51.96 MB` est. deduped R2 stored). Note: `CFB_MODEL_DATA_ROOT` was not mounted during the scan.
  - Pinned, secret-scanned inventory report: `session_logs/2026-12-20/n1d-02-inventory-report.json` (`sha256=d5ff01cbb983a397d12d41b015cd65d2ba36b8893e2aed5135d2fb40507aa00c`); full narrative log: `session_logs/2026-12-20/n1d-02-historical-2026-inventory.md`.
  - **Pre-Phase 2 CI PostgreSQL coverage fix (2026-12-21, owner/Codex-directed mechanical amendment):** Updated `.github/workflows/ci.yml` to exclude `tests/test_season_archive_restore_pg.py` and `tests/test_season_archive_backfill.py` from `general`, include both in `database`, assert `cks_picks_cfb.season.archive.find_postgres_binaries()` alongside `tests.pg_harness.find_pg_bin()`, and enforce zero skipped tests via `junit-database.xml`. Re-validated with `-W error` (`136` pure unit + `182` PostgreSQL = `318 passed, 0 failed, 0 skipped`). Evidence, Bucket Lock rehearsal audit, and Cloudflare dashboard walkthrough recorded in `session_logs/2026-12-21/n1d-02b-ci-pg-coverage-and-phase2-readiness.md`.
  - **Phase 2 Bucket Lock `409` rehearsal completion & provider-behavior amendment (2026-12-21, owner/Codex-approved):**
    - Initial live rehearsal (`rehearsal-locked/n1b/20261221140148z-lock-8e3671`) proved Cloudflare R2 returns `409 ObjectLockedByBucketPolicy` on `PutObject`, `CompleteMultipartUpload`, **and `AbortMultipartUpload`** across locked prefixes (even uncommitted keys). Because Bucket Locks take precedence over lifecycle rules in R2, do **not** assume the 7-day `AbortIncompleteMultipartUpload` lifecycle rule overrides an Indefinite Bucket Lock.
    - Amended `_run_locked_prefix_experiment()` (`rehearsal.py`) to preserve both `409` overwrite checks, add independent read-only byte-identity verification of both locked objects, require an explicit `AbortMultipartUpload` attempt, accept exact `ObjectLockedByBucketPolicy` while failing closed on all unrelated errors, and preserve truthful `multipart_aborts_unresolved` metrics (backed by 5-scenario regression suite in `test_season_archive_r2.py`; `142 passed, 0 failed, 0 skipped` with `-W error`).
    - Re-ran Phase 2 live rehearsal cleanly (`rehearsal/n1b/20261221141627z-9ea4ba53` + `rehearsal-locked/n1b/20261221141627z-lock-9f6418`, `exit code 0`, `2m00s`, `overall_passed=true`): receipt pinned & secret-scanned at `session_logs/2026-12-20/n1d-03-bucket-lock-rehearsal-receipt.json` (`sha256=adbeff5819002601c6876fc8dd50d515dca653a3ad1be2200151f0351f67d29e`); canonical `archives/season-releases/v1` confirmed empty (`0` objects, `0` incomplete multiparts); max compressed artifact across all 10 eligible bundles verified at `7,328,782 B` (`6.989 MiB`); full failure chronicle, incomplete-multipart inventory (`5` temporary `rehearsal-locked/` uploads), and fail-closed single-part-only canonical write proposal recorded in `session_logs/2026-12-21/n1d-03a-bucket-lock-rehearsal.md`.
  - **Single-part-only canonical policy & temporary rehearsal multipart cleanup (2026-12-21, owner-approved):**
    - Implemented `CANONICAL_MAX_SINGLE_PART_BLOB_BYTES = 64 MiB` (`67,108,864 B`) and structural canonical multipart prohibition in `r2_store.py` (`allow_multipart_uploads=False` in `mode="canonical"`, rejecting `allow_multipart_uploads=True` and `> 64 MiB` caps with `ArchiveValidationError`, guarding `_create_multipart_with_retry()` and `_upload_blob_multipart()`, and failing closed in `store_gzip_blob_once()` before any remote call) plus whole-bundle compressed-size preflight validation in `builder.py:create_prepared_archive()` before Step 1 writes. Preserved all rehearsal multipart functionality and `N1a`/`N1b`/`N1c` hashes/compatibility.
    - Verified removal of the temporary `rehearsal-locked/n1b/` Bucket Lock (`412 PreconditionFailed` on existing sentinel) and explicitly aborted ONLY the exact `5` documented incomplete multipart uploads under the two temporary rehearsal prefixes (`0` remaining bucket-wide, completed objects untouched, `CANONICAL_EMPTY=True`).
    - Re-validated cleanly: **`328 passed, 0 failed, 0 skipped`** across all 7 affected archive & PostgreSQL suites under `-W error` (`146` pure unit + `182` PostgreSQL), plus full `make check` passing (`4,729 passed, 0 failed` in Python; `578` web publication; `14` noon-dispatch; strict MkDocs, web lint/typecheck/build all green). Evidence recorded in `session_logs/2026-12-21/n1d-03b-single-part-canonical-and-cleanup.md`.
  - **Phase 2 completion & Phase 3 read-only dry run (2026-12-21):**
    - Owner applied permanent Indefinite Bucket Lock rule `canonical-season-releases-v1-indefinite` on `cks-picks-cfb-archive` scoped strictly to `archives/season-releases/v1/` (Status: `Enabled`), recorded in `session_logs/2026-12-20/n1d-03-retention-configuration.md`.
    - Confirmed `archives/season-releases/v1` empty (`0` objects, `0` incomplete multiparts bucket-wide) and executed strictly read-only `scripts/ops/backfill_r2_archive.py --dry-run` (`CFB_R2_ARCHIVE_READ_*` only, zero write credentials, `exit code 0`, `88.63s`, `10/10` eligible bundles validated, `writer_metrics=null`, `HeadObject=24`): receipt `session_logs/2026-12-21/n1d-04a-canonical-backfill-dryrun-receipt.json` (`sha256=7246ff8ac706d62aed95646604322f86d8fd97c74eb413c0a12f7c7e9f6c225d`, secret-scanned clean) and report `session_logs/2026-12-21/n1d-04a-canonical-backfill-dryrun.md`.
    - Verified `187/187` artifact slots across all 10 eligible bundles comply with `64 MiB` single-part cap (max `7,328,782 B` / `6.989 MiB`, `9.16x` headroom); exact projected canonical footprint: `162` objects (`118` unique blobs = `44.39 MiB` exact deduped + `44` metadata including `14` release bindings); pilot (`season-2026-85c47f754f2351405181a679`): `24` objects (`19` blobs = `11.34 MiB` + `5` metadata).
  - **Gate:** Stopped after Phase 3 read-only dry run pending explicit owner authorization for Phase 3 canonical backfill writes (pilot first, then remaining 9 eligible bundles), Neon changes, merging, or pushing.
- **Isolation rule:** Work exclusively inside `/Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.worktrees/n1a-local-release-archive` on `infra/n1d-historical-backfill`. Preserve `infra/n1a-local-release-archive` (`9acaa719`), `infra/n1b-r2-release-archive` (`e8766b88`), `infra/n1c-disposable-pg-restore` (`1187ee68`), root `dev`, and Claude's V6 research untouched. Commit locally; never merge or push.
- **Amendment rule:** Mechanical implementation adjustments preserving interfaces, invariants, and phase gates must be recorded here; any material conflict or apparent need to modify an out-of-scope file requires an immediate stop and escalation back to Sol.

### Consolidated Terra Execution Prompt (Phase 1 — Offline Tooling + Read-Only 2026 Inventory Only)

```text
Use the repository-local implement-plan skill and execute Phase 1 ONLY (Tasks 1–3: offline inventory/backfill tooling + tests, followed by the strictly read-only live 2026 historical inventory) from the approved contract:

docs/plans/2026-12-20/n1d-historical-backfill.md

Work exclusively in /Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.worktrees/n1a-local-release-archive on branch infra/n1d-historical-backfill.

Treat the contract as authoritative. Reuse existing N1a/N1b/N1c archive, R2, and disposable PostgreSQL infrastructure without redesigning it. Enforce server-side read-only Neon connections (`default_transaction_read_only=on`, `_server_read_only(cur)`) via existing restricted pipeline wrappers (`with_preview_env.sh` PREVIEW_DATABASE_URL, `with_production_pipeline_env.sh` DATABASE_URL) and strictly read-only R2 archive credentials (`CFB_R2_ARCHIVE_READ_*`). Never fabricate missing artifacts or weaken N1a/N1b/N1c certification rules.

Execute Tasks 1–2 offline first and pass all offline validation gates (unit suites, disposable-PG suites with 0 skipped, Ruff, contracts, quality registry, strict MkDocs, git diff --check). Only after Tasks 1–2 pass, execute Task 3 (read-only 2026 historical inventory) with ZERO writes to Neon, R2, or local artifacts. Secret-scan and path-scan the emitted inventory report (`session_logs/2026-12-20/n1d-02-inventory-report.json`), write `session_logs/2026-12-20/n1d-02-historical-2026-inventory.md`, update the contract's Phase 1 notes, and commit locally on `infra/n1d-historical-backfill`.

STOP after Phase 1 (Task 3). Do NOT execute Phase 2 (Bucket Lock rehearsal / retention changes) or Phase 3 (canonical R2 backfill writes). Do not touch Neon with writes, R2 with writes, Bucket Lock rules, pruning, dev, other worktrees, merges, or pushes.
```
