# Session: N1d Phase 2 Bucket Lock Rehearsal Amendment, Live Rerun & Multipart Risk Proposal

## TL;DR

- **Worked On:** Investigated the initial live Phase 2 Bucket Lock rehearsal failure (`rehearsal-locked/n1b/20261221140148z-lock-8e3671`), implemented the owner/Codex-approved narrow rehearsal amendment (`rehearsal.py`) and 5-category regression suite (`test_season_archive_r2.py`), verified exact maximum compressed artifact sizes across all 10 eligible 2026 bundles, inventoried outstanding incomplete multipart uploads in `cks-picks-cfb-archive` read-only, documented a fail-closed single-part-only canonical write proposal, and executed the amended Phase 2 live rehearsal rerun under fresh prefixes.
- **Outcome:** Amended Phase 2 live rehearsal **passed (`exit code 0`, `2m00s`, `13/13` mandatory unlocked checks + amended `bucket_lock_409_experiment` passed, `0` retries)**. Both single-part `PutObject(IfNoneMatch="*")` and multipart `CompleteMultipartUpload(IfNoneMatch="*")` returned exact `409 ObjectLockedByBucketPolicy` with independent read-only byte-identity preservation (`single_part_original_bytes_preserved=true`, `multipart_original_bytes_preserved=true`), explicit `AbortMultipartUpload` was attempted (`multipart_aborts_attempted=1`), and truthful cleanup metrics recorded `multipart_abort_succeeded=false`, `multipart_aborts_unresolved=1`, `multipart_abort_outcome="blocked_by_bucket_lock_409"`. Canonical `archives/season-releases/v1` remains empty (`CANONICAL_EMPTY=True`, `0` incomplete multipart uploads).
- **Plan Contract:** [`docs/plans/2026-12-20/n1d-historical-backfill.md`](../../docs/plans/2026-12-20/n1d-historical-backfill.md)
- **Pinned Receipt:** [`session_logs/2026-12-20/n1d-03-bucket-lock-rehearsal-receipt.json`](../2026-12-20/n1d-03-bucket-lock-rehearsal-receipt.json) (`sha256=adbeff5819002601c6876fc8dd50d515dca653a3ad1be2200151f0351f67d29e`, secret-scanned clean)
- **Approval / Status:** `In Progress` — Phase 2 live Bucket Lock `409` rehearsal complete; stopped before permanent Indefinite Bucket Lock on `archives/season-releases/v1/` and before Phase 3 canonical backfill pending owner/Codex review of the single-part-only canonical write safeguard proposal.
- **Blockers:** `None` (stopped per gate before permanent retention configuration).
- **Next:** Owner & Codex review the proposed fail-closed single-part-only canonical write policy (recommended before enabling permanent Indefinite Bucket Lock and Phase 3), remove/expire the temporary 1-day lock on `rehearsal-locked/n1b/` to dispose of the 5 temporary rehearsal incomplete multipart uploads, and then authorize Step C permanent lock + Phase 3.

**tags:** ["rehearsal", "infrastructure", "archive", "r2", "bucket-lock", "n1d", "live-verification"]

## 1. Original Phase 2 Live Failure & Root-Cause Evidence

- **Initial live run (`2026-12-21T14:01Z`, prefixes `rehearsal/n1b/20261221140148z-03513f35` and `rehearsal-locked/n1b/20261221140148z-lock-8e3671`, `2m04s`):**
  - All `13/13` mandatory unlocked checks passed (`403 AccessDenied`, `412 PreconditionFailed` on single-part and multipart, unlocked `AbortMultipartUpload` returning `204`).
  - Single-part locked `PutObject(IfNoneMatch="*")` passed (`409 ObjectLockedByBucketPolicy`).
  - Multipart locked `CompleteMultipartUpload(IfNoneMatch="*")` returned `409 ObjectLockedByBucketPolicy` and `_upload_blob_multipart()` cleanly returned `created=False` (zero overwrite), **but** `rehearsal.py:843` failed closed with `ArchiveIntegrityError: locked multipart probe did not confirm both 409 ObjectLockedByBucketPolicy and explicit AbortMultipartUpload cleanup`.
- **Direct live Cloudflare R2 diagnostic against `rehearsal-locked/n1b/20261221140148z-lock-8e3671`:**
  - `PutObject(IfNoneMatch=True)` on existing locked sentinel → `HTTP 409 ObjectLockedByBucketPolicy`
  - `PutObject(IfNoneMatch=False)` on existing locked sentinel → `HTTP 409 ObjectLockedByBucketPolicy`
  - `CompleteMultipartUpload(IfNoneMatch=True)` on existing locked blob → `HTTP 409 ObjectLockedByBucketPolicy`
  - `CompleteMultipartUpload(IfNoneMatch=False)` on existing locked blob → `HTTP 409 ObjectLockedByBucketPolicy`
  - `AbortMultipartUpload` on existing locked blob → **`HTTP 409 ObjectLockedByBucketPolicy`**
  - `CreateMultipartUpload` + `AbortMultipartUpload` on a brand-new, never-completed key (`_diag_uncommitted_mp_only.bin`, `HeadObject -> 404`) → **`HTTP 409 ObjectLockedByBucketPolicy`**
- **Engineering implication:** Cloudflare R2's Bucket Lock policy blocks `AbortMultipartUpload` across the entire locked prefix regardless of whether a finalized object exists at the key. Furthermore, because Bucket Lock rules take precedence over lifecycle rules in Cloudflare R2, **we must NOT assume the 7-day `AbortIncompleteMultipartUpload` lifecycle rule overrides an Indefinite Bucket Lock for incomplete multipart uploads.**

## 2. Amended Acceptance Criteria & Regression Tests

- **Amended `_run_locked_prefix_experiment()` (`src/cks_picks_cfb/season/archive/rehearsal.py`):**
  1. Preserves mandatory `409 ObjectLockedByBucketPolicy` overwrite protection on both single-part `PutObject(IfNoneMatch="*")` (now tested with a conflicting payload) and `> 5 MiB` multipart `CompleteMultipartUpload(IfNoneMatch="*")`.
  2. Independently reads back both the locked sentinel (`_lock_sentinel.json`) and the locked multipart blob (`decompress_stream` checking exact `stored_sha256`, `stored_size_bytes`, `raw_sha256`, `raw_size_bytes`) via fresh `R2ArchiveStoreReader` instances after the rejected `409` writes, failing closed on any byte mismatch.
  3. Requires an explicit `AbortMultipartUpload` attempt (`multipart_aborts_attempted` delta `>= 1`), failing closed if skipped.
  4. Preserves truthful cleanup metrics (`r2_store.py` unchanged): unresolved aborts remain in `multipart_aborts_unresolved` with `multipart_abort_succeeded=False` and are never misreported as successful cleanup.
  5. Accepts either `"confirmed"` (`succeeded >= 1, unresolved == 0`) or `"blocked_by_bucket_lock_409"` (`succeeded == 0, unresolved >= 1`, every new diagnostic matching exact `key == blob_key` and `error_type == "ObjectLockedByBucketPolicy"`), and fails closed on every other abort error (`403`, `500`, `400`, timeout, etc.).
- **New regression tests (`tests/test_season_archive_r2.py`):**
  - `test_locked_prefix_experiment_successful_and_policy_blocked_cleanup` (both `"confirmed"` and real-R2 `"blocked_by_bucket_lock_409"` with truthful `multipart_abort_succeeded is False` / `multipart_aborts_unresolved == 1` assertions)
  - `test_locked_prefix_experiment_fails_on_unexpected_abort_error` (parametrized across `403 AccessDenied`, `500 InternalError`, `400 InvalidArgument`)
  - `test_locked_prefix_experiment_fails_on_missing_abort_attempt`
  - `test_locked_prefix_experiment_fails_on_byte_identity_mismatch` (tampered single-part sentinel + substituted gzip multipart blob)

## 3. Actual Maximum Compressed Artifact Size Across All 10 Eligible 2026 Bundles

Measured exact `gzip(compresslevel=6, mtime=0)` sizes across all `10` eligible bundles (`187` artifact slots total):

| Week | Run ID | Projection Set | Files | Max Compressed Artifact | Max Raw Size | File |
|---:|---|---|---:|---:|---:|---|
| 7 | `season-2026-a45c8f0d77eb46e0b5a7604c` | `core_v1` | 18 | `1,860,965 B` (`1.775 MiB`) | `37,047,052 B` | `serving-projections.json` |
| 7 | `season-2026-58b22e1d6b2ffc4d752b105f` | `core_v1` | 18 | `2,122,085 B` (`2.024 MiB`) | `38,261,920 B` | `serving-projections.json` |
| 7 | `season-2026-d0272a48d3a0252fd4196db3` | `core_v1` | 18 | `2,122,160 B` (`2.024 MiB`) | `38,261,920 B` | `serving-projections.json` |
| 8 | `season-2026-b1e0ac13c88baf86b97ab213` | `charts_v1` | 19 | `2,688,344 B` (`2.564 MiB`) | `45,955,030 B` | `serving-projections.json` |
| 8 | `season-2026-125158328e025fb89c96ce0d` | `resume_v1` | 19 | `2,892,152 B` (`2.758 MiB`) | `47,302,507 B` | `serving-projections.json` |
| 8 | `season-2026-2cdf8916d915e21b3f25fa71` | `resume_v1` | 19 | `2,892,740 B` (`2.759 MiB`) | `47,300,828 B` | `serving-projections.json` |
| 8 | `season-2026-ac3d6668440e1f3494ba92da` | `resume_v1` | 19 | `2,892,783 B` (`2.759 MiB`) | `47,300,828 B` | `serving-projections.json` |
| 9 | `season-2026-7a59b8a92d0f7a85ca0a377b` | `resume_v1` | 19 | `3,367,982 B` (`3.212 MiB`) | `54,246,268 B` | `serving-projections.json` |
| 15 | `season-2026-85c47f754f2351405181a679` | `resume_v2` | 19 | `7,326,405 B` (`6.987 MiB`) | `94,217,176 B` | `serving-projections.json` |
| 15 | `season-2026-0b05a41b44b750330074c196` | `resume_v2` | 19 | **`7,328,782 B` (`6.989 MiB`)** | `94,217,161 B` | `serving-projections.json` |

- **Overall maximum compressed artifact across all 187 slots:** **`7,328,782 B` (`6.9893 MiB`)** (`2.29x` headroom under `16 MiB`, `4.58x` under `32 MiB`, **`9.16x` under `64 MiB`**). Every non-projection Parquet/JSON file is `< 1.9 MiB` compressed.

## 4. Read-Only Incomplete Multipart Upload Inventory & Disposition

Verified via read-only `ListMultipartUploads` using `CFB_R2_ARCHIVE_READ_*` (confirmed supported by the `Object Read` token) both before and after the Phase 2 rerun:

| Prefix | Incomplete Uploads (Post-Rerun) | Exact Keys & Initiated (UTC) | Disposition |
|---|---:|---|---|
| `archives/season-releases/v1/` | **`0`** | None (`CANONICAL_EMPTY=True`) | Clean |
| `rehearsal/` | **`0`** | None | Clean (all unlocked aborts confirmed) |
| `rehearsal-locked/` | **`5`** | 4 under `rehearsal-locked/n1b/20261221140148z-lock-8e3671/` (`14:03:50Z`, `14:05:04Z`, `14:05:06Z` ~5 MiB each; `14:08:15Z` 0 B) + 1 under `rehearsal-locked/n1b/20261221141627z-lock-9f6418/` (`14:18:22Z`, ~5.25 MiB) | Scoped strictly under the **temporary 1-day** `n1d-temp-rehearsal-lock-1d` rule (~`20.5 MiB` total parts). Once the owner deletes the temporary lock rule (or after its 24-hour lock expires), the 5 uploads can be aborted explicitly (or cleared by the 7-day `AbortIncompleteMultipartUpload` lifecycle rule once unlocked). Zero impact on canonical storage. |

## 5. Proposal: Fail-Closed Single-Part-Only Policy for Canonical Archive Writes (For Owner & Codex Review — Not Yet Implemented)

Because Cloudflare R2 blocks `AbortMultipartUpload` with `409 ObjectLockedByBucketPolicy` under a Bucket Lock rule — and we must not assume the 7-day `AbortIncompleteMultipartUpload` lifecycle rule overrides an Indefinite Bucket Lock — any failed or racing multipart upload under `archives/season-releases/v1/` risks leaving permanently un-abortable multipart parts.

### Proposed Design
- **Config policy on `R2ArchiveConfig`:**
  - Add `allow_multipart_uploads: bool` defaulting to **`False` when `mode == "canonical"`** and `True` when `mode == "rehearsal"` (preserving full rehearsal multipart coverage).
  - Add `max_single_part_blob_bytes: int = 64 * 1024 * 1024` (`64 MiB`, validated `<= limits.max_compressed_artifact_bytes` and `<= 5 GiB` R2 single-part limit).
  - Reject enabling `allow_multipart_uploads=True` in `mode="canonical"` unless explicitly opted in via code (never via ambient env var), so canonical paths default fail-closed to single-part `PutObject` only.
- **Enforcement in `R2ArchiveStoreWriter.store_gzip_blob_once()`:**
  - After streaming gzip compression to local scratch and running the `HeadObject` pre-check (if object already exists, verify `ContentLength` and reuse without uploading):
  - If `not self._config.allow_multipart_uploads`:
    - If `stats.stored_size_bytes > self._config.max_single_part_blob_bytes`: **fail closed immediately** with `ArchiveResourceLimitError` before calling `CreateMultipartUpload`, reporting `stored_size_bytes`, `max_single_part_blob_bytes`, and why canonical multipart is disabled under Indefinite Bucket Lock.
    - Otherwise upload atomically via `_upload_blob_single_part()` (`PutObject(IfNoneMatch="*", ContentMD5=...)`).
  - **Zero `CreateMultipartUpload` calls can ever be issued against `archives/season-releases/v1/`.**
- **Compatibility & Zero-Impact Guarantees:**
  - Zero change to `N1a` bundle/manifest/blob identities (`bundle_id`, `stored_sha256`, `archive-manifest.json`).
  - Zero change to `R2ArchiveStoreReader` (still streams blobs in `1 MiB` chunks up to `256 MiB`) or `N1c` disposable PG restoration.
  - Memory footprint: `_upload_blob_single_part()` currently reads `stored_size_bytes` via `os.pread` into a single `bytes` buffer (`<= 64 MiB` peak, ~`7 MiB` for today's Week 15 peak — negligible on both local macOS and GitHub Actions `7 GB` runners).
- **Future Scalability Implications:**
  - At `64 MiB` single-part cap, canonical writes have **`9.16x` headroom** over the largest real 2026 compressed file (`6.989 MiB`), and future `N2` `source_versions` JSONB slimming will reduce `serving-projections.json` even further.
  - If a future season ever produces a single compressed artifact `> 64 MiB`, the fail-closed error forces a deliberate choice: (1) stream `PutObject` `Body` directly from a seekable file handle so the single-part cap can safely rise to `128–256 MiB` (still far below R2's `5 GiB` single-part limit), (2) split `serving-projections.json` into per-table compressed blobs in a future `season_release_archive_v2` schema, or (3) re-enable multipart only if Cloudflare R2 permits `AbortMultipartUpload` on uncommitted keys under Bucket Lock.

## 6. Amended Phase 2 Live Rehearsal Results

- **Prefixes:** `rehearsal/n1b/20261221141627z-9ea4ba53` + `rehearsal-locked/n1b/20261221141627z-lock-9f6418`
- **Duration:** `117,553.96 ms` (`117.55 s` / `2m00s` wall), `exit code 0`, `overall_passed=true`, `mandatory_checks_complete=true`, `missing_mandatory_checks=[]`, `retries_by_operation={}`
- **`bucket_lock_409_experiment` live results:**
  - `single_part_409_observed=true`, `single_part_original_bytes_preserved=true` (`sha256=8ca818af...`)
  - `multipart_409_observed=true`, `multipart_original_bytes_preserved=true` (`stored_sha256=40e58a79...`, `raw_sha256=91bb8729...`)
  - `multipart_abort_attempted=true`, `multipart_abort_succeeded=false`, `multipart_abort_blocked_by_policy_409=true`, `multipart_abort_outcome="blocked_by_bucket_lock_409"`
  - `metrics`: `conflicts_409_lock_count=2`, `multipart_aborts_attempted=1`, `multipart_aborts_succeeded=0`, `multipart_aborts_unresolved=1`, `unresolved_abort_diagnostics=[{"error_type": "ObjectLockedByBucketPolicy", "key": "rehearsal-locked/n1b/20261221141627z-lock-9f6418/blobs/sha256/40/40e58a79..."}]`
- **Unlocked rehearsal (`rehearsal/n1b/20261221141627z-9ea4ba53`):** `13/13` checks passed, `writer_metrics.multipart_aborts_unresolved=0`, `orphan_report` clean (`4` committed bundles, `1` expected standalone `> 5 MiB` test blob, `0` uncommitted manifests/runs, `0` unparseable keys).

## Files Modified

- `src/cks_picks_cfb/season/archive/rehearsal.py` — Amended `_run_locked_prefix_experiment()` with conflicting sentinel overwrite, independent read-only byte-identity verification of both locked objects, mandatory abort-attempt assertion, and truthful `"confirmed"` vs. `"blocked_by_bucket_lock_409"` classification.
- `tests/test_season_archive_r2.py` — Added `block_locked_multipart_abort` mode to `FakeR2Bucket` and regression tests for successful cleanup, policy-blocked cleanup, unexpected abort errors (`403`/`500`/`400`), missing abort attempts, and sentinel/blob byte-identity failures.
- `session_logs/2026-12-20/n1d-03-bucket-lock-rehearsal-receipt.json` — Secret-scanned, path-scanned Phase 2 live rehearsal receipt (`sha256=adbeff5819002601c6876fc8dd50d515dca653a3ad1be2200151f0351f67d29e`).
- `session_logs/2026-12-21/n1d-03a-bucket-lock-rehearsal.md` — This session log.
- `docs/plans/2026-12-20/n1d-historical-backfill.md` — Recorded the Phase 2 rehearsal amendment, live receipt SHA-256, and pre-permanent-lock single-part-only recommendation.

## Validation

- [x] Offline unit & regression suites (`PYTHONPATH=src:. ../../.venv/bin/pytest -q -W error tests/test_season_archive_local.py tests/test_season_archive_r2.py tests/test_season_archive_inventory.py tests/test_season_release.py`) → **`142 passed, 0 failed, 0 skipped`** (`24.58s`)
- [x] `ruff format --check` & `ruff check` (`All checks passed!`)
- [x] `contracts/validation.py` (`Contracts validation passed.`) & `cks_picks_cfb.quality --verify-registry` (`{"checks": 32, "problems": []}`)
- [x] Live amended Phase 2 rehearsal (`exit code 0`, `2m00s`, `overall_passed=true`, `13/13` unlocked + amended `bucket_lock_409_experiment` passed)
- [x] Automated secret & path scan on `session_logs/2026-12-20/n1d-03-bucket-lock-rehearsal-receipt.json` (`SCAN_CLEAN: True`) & `/tmp` hygiene (`LEFTOVER_TMP: []`)
- [x] Post-rerun read-only R2 check (`CANONICAL_EMPTY: True`, `0` canonical incomplete multiparts, `0` unlocked rehearsal incomplete multiparts, `5` temporary `rehearsal-locked/` incomplete multiparts)
- [x] `mkdocs build --strict` and `git diff --check`

## Amendments and Blockers

- **Owner/Codex-approved Phase 2 rehearsal amendment (2026-12-21):** Updated `_run_locked_prefix_experiment()` to reflect verified Cloudflare R2 Bucket Lock behavior (`AbortMultipartUpload` returns `409 ObjectLockedByBucketPolicy` across locked prefixes) while adding independent byte-identity verification, requiring an explicit abort attempt, failing closed on all unrelated errors, and preserving truthful `multipart_aborts_unresolved` metrics.

## Handoff Notes

- **Resume at:** Owner & Codex review the proposed fail-closed single-part-only canonical write policy (`allow_multipart_uploads=False`, `max_single_part_blob_bytes=64 MiB` in `mode="canonical"`). **Recommended sequence before Phase 3:** (1) implement & test the single-part-only canonical write safeguard, (2) owner deletes the temporary 1-day `n1d-temp-rehearsal-lock-1d` rule and confirms the 5 temporary rehearsal multiparts are cleared/aborted, (3) owner applies Step C permanent Indefinite Bucket Lock strictly on `archives/season-releases/v1/`, and (4) owner authorizes Phase 3 canonical backfill.
- **Watch out for:** Do NOT enable permanent Indefinite Bucket Lock on `archives/season-releases/v1/` until the owner decides on the single-part-only canonical write safeguard; never assume 7-day lifecycle cleanup overrides an Indefinite Bucket Lock.
