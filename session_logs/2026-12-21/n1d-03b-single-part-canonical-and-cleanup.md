# Session: N1d Single-Part-Only Canonical Policy & Temporary Multipart Cleanup

## TL;DR

- **Worked On:** Implemented the owner-approved `64 MiB` fail-closed single-part-only canonical archive write policy (`r2_store.py`, `builder.py`, `__init__.py`) with full boundary/regression tests (`test_season_archive_r2.py`), verified removal of the temporary `rehearsal-locked/n1b/` Bucket Lock rule, explicitly aborted only the 5 documented incomplete multipart uploads from the Phase 2 rehearsals, and ran all affected archive/PostgreSQL suites (`-W error`, `0` skips) plus full `make check`.
- **Outcome:** Canonical mode (`mode="canonical"`) now structurally prohibits multipart uploads (`allow_multipart_uploads=False`, `CANONICAL_MAX_SINGLE_PART_BLOB_BYTES = 64 MiB`), rejects contradictory configuration overrides (`ArchiveValidationError`), pre-validates entire bundles before initiating any remote upload (`ArchiveResourceLimitError`, zero remote writes), and preserves existing `N1a`/`N1b`/`N1c` hashes, conditional `PutObject(IfNoneMatch="*")`, idempotency, conflict checks, and rehearsal multipart functionality. Temporary lock removal was confirmed (`412 PreconditionFailed` on existing sentinel), all `5/5` documented rehearsal incomplete multiparts were aborted (**`0` incomplete multipart uploads remaining bucket-wide**, all completed objects untouched, `CANONICAL_EMPTY=True`), and all validation gates passed (**`328 passed, 0 failed, 0 skipped`** across all 7 affected archive & PostgreSQL suites under `-W error`, plus full `make check`).
- **Plan Contract:** [`docs/plans/2026-12-20/n1d-historical-backfill.md`](../../docs/plans/2026-12-20/n1d-historical-backfill.md)
- **Approval / Status:** `In Progress` — All Phase 2 engineering prerequisites, rehearsal verification, and rehearsal multipart cleanup are complete. Ready for owner to apply permanent Indefinite Bucket Lock on `archives/season-releases/v1/` and then authorize Phase 3 canonical backfill.
- **Blockers:** `None` (stopped per gate before permanent retention configuration, canonical archive writes, Phase 3 backfill, Neon changes, merging, or pushing).
- **Next:** Owner applies the exact permanent Indefinite Bucket Lock rule on `cks-picks-cfb-archive` scoped strictly to `archives/season-releases/v1/`, records non-secret confirmation for `n1d-03-retention-configuration.md`, and authorizes Phase 3 canonical backfill (`--dry-run` → pilot `season-2026-85c47f754f2351405181a679` → remaining 9 eligible bundles).

**tags:** ["implementation", "infrastructure", "archive", "r2", "bucket-lock", "n1d"]

## Work Completed

### 1. Fail-Closed `64 MiB` Single-Part-Only Canonical Archive Policy

- **`src/cks_picks_cfb/season/archive/r2_store.py` & `__init__.py`:**
  - Added and exported `CANONICAL_MAX_SINGLE_PART_BLOB_BYTES = 64 * 1024 * 1024` (`67,108,864` bytes = `64 MiB`, `9.16x` headroom over the verified `6.989 MiB` 2026 peak compressed artifact).
  - Extended `R2ArchiveConfig` with `allow_multipart_uploads: bool | None = None` and `max_single_part_blob_bytes: int = CANONICAL_MAX_SINGLE_PART_BLOB_BYTES`:
    - `mode="canonical"` defaults `allow_multipart_uploads=False` and **rejects `allow_multipart_uploads=True`** or `max_single_part_blob_bytes > 64 MiB` / `<= 0` with `ArchiveValidationError` (making contradictory configuration overrides impossible via either direct construction or `reader_from_env`/`writer_from_env`).
    - `mode="rehearsal"` defaults `allow_multipart_uploads=True`, preserving all existing rehearsal multipart functionality.
    - `validate_reader_writer_pair()` enforces matching `allow_multipart_uploads` and `max_single_part_blob_bytes`.
  - Added structural defense-in-depth on `R2ArchiveStoreWriter`:
    - `single_part_only_max_blob_bytes` returns `max_single_part_blob_bytes` in canonical/single-part-only mode (else `None`).
    - `_assert_multipart_allowed()` guards both `_create_multipart_with_retry()` and `_upload_blob_multipart()`, making `CreateMultipartUpload` structurally unreachable in canonical mode.
    - `store_gzip_blob_once()` enforces `stats.stored_size_bytes <= single_part_cap` **before** any remote `HeadObject` or `PutObject` call, raising `ArchiveResourceLimitError` with zero remote calls on oversized blobs, and uploads all valid canonical blobs strictly via `_upload_blob_single_part()` (`PutObject(IfNoneMatch="*", ContentMD5=...)`).
- **`src/cks_picks_cfb/season/archive/builder.py`:**
  - Added whole-bundle pre-upload compressed-size validation in `create_prepared_archive()` whenever `store.single_part_only_max_blob_bytes` is set: streams every artifact through `compress_gzip_stream(..., lambda _chunk: None)` locally and verifies `stored_size_bytes <= single_part_cap` and `total_stored_bytes <= max_total_bundle_stored_bytes` **before Step 1 initiates any remote upload** (preventing partial orphan blob uploads under Indefinite Bucket Lock).
- **`tests/test_season_archive_r2.py`:**
  - `test_canonical_single_part_config_prohibits_multipart_and_overrides`: default canonical/rehearsal modes, contradictory override rejection (`allow_multipart_uploads=True`, `> 64 MiB`, `<= 0`, pair mismatch), and direct `_create_multipart_with_retry` prohibition (`0` API calls).
  - `test_canonical_single_part_exact_64mib_boundaries_and_zero_upload_on_oversize`: exact `64 MiB - 1` (`67,108,863 B`), `64 MiB` (`67,108,864 B`), and `64 MiB + 1` (`67,108,865 B`) compressed boundary verification proving single-part `PutObject` at `<= 64 MiB` (`0` multipart calls even when `part_size_bytes=5 MiB`) and zero remote API calls/objects at `64 MiB + 1`.
  - `test_canonical_whole_bundle_preflight_rejects_oversized_before_any_remote_write`: proves a 19-file canonical bundle with one oversized artifact aborts before uploading any of the other 18 artifacts (`write_ops == []`, `bucket.objects == {}`, `bucket.multiparts == {}`).
  - `test_canonical_single_part_preserves_hashes_idempotency_conflicts_and_recovery`: proves bit-for-bit identical `bundle_id` and `archive_manifest_sha256` against `LocalArchiveStore`, idempotent reuse under active Bucket Lock, Class C conflict refusal, release binding, and independent read-only byte-exact recovery.

### 2. Temporary Rehearsal Bucket Lock Verification & Scoped Multipart Cleanup

- **Lock removal verification (non-destructive):** `PutObject(IfNoneMatch="*")` against existing `rehearsal-locked/n1b/20261221141627z-lock-9f6418/_lock_sentinel.json` returned exact `HTTP 412 PreconditionFailed` (not `409 ObjectLockedByBucketPolicy`), confirming the temporary Bucket Lock rule on `rehearsal-locked/n1b/` was removed without modifying or deleting any completed object.
- **Scoped abort of ONLY the exact 5 documented incomplete multipart uploads:**
  1. `rehearsal-locked/n1b/20261221140148z-lock-8e3671/_diag_uncommitted_mp_only.bin` (`2026-12-21T14:08:15Z`)
  2. `rehearsal-locked/n1b/20261221140148z-lock-8e3671/blobs/sha256/40/40e58a790a9bca2b48615d91b023bee767ba7ae577b87f2a9013aa01b439d3bb` (`2026-12-21T14:03:50Z`)
  3. `rehearsal-locked/n1b/20261221140148z-lock-8e3671/blobs/sha256/40/40e58a790a9bca2b48615d91b023bee767ba7ae577b87f2a9013aa01b439d3bb` (`2026-12-21T14:05:04Z`)
  4. `rehearsal-locked/n1b/20261221140148z-lock-8e3671/blobs/sha256/40/40e58a790a9bca2b48615d91b023bee767ba7ae577b87f2a9013aa01b439d3bb` (`2026-12-21T14:05:06Z`)
  5. `rehearsal-locked/n1b/20261221141627z-lock-9f6418/blobs/sha256/40/40e58a790a9bca2b48615d91b023bee767ba7ae577b87f2a9013aa01b439d3bb` (`2026-12-21T14:18:22Z`)
- **Post-cleanup read-only verification (`CFB_R2_ARCHIVE_READ_*`):**
  - Remaining incomplete multipart uploads: **`0` bucket-wide**, **`0`** under `archives/season-releases/v1/`, **`0`** under `rehearsal/`, **`0`** under `rehearsal-locked/`.
  - Completed rehearsal objects untouched (`2` in `20261221140148z-lock-8e3671/`, `2` in `20261221141627z-lock-9f6418/`; zero `DeleteObject` calls).
  - Canonical `archives/season-releases/v1` confirmed empty (`CANONICAL_EMPTY: True`).

## Files Modified

- `src/cks_picks_cfb/season/archive/r2_store.py` — Implemented `CANONICAL_MAX_SINGLE_PART_BLOB_BYTES` (`64 MiB`), structural canonical multipart prohibition, override rejection, and pre-upload blob size guard.
- `src/cks_picks_cfb/season/archive/builder.py` — Added whole-bundle compressed-size preflight validation before Step 1 remote writes for single-part-only stores.
- `src/cks_picks_cfb/season/archive/__init__.py` — Exported `CANONICAL_MAX_SINGLE_PART_BLOB_BYTES`.
- `tests/test_season_archive_r2.py` — Added exact `64 MiB` boundary, override rejection, canonical multipart prohibition, whole-bundle preflight, and canonical compatibility regression tests.
- `docs/plans/2026-12-20/n1d-historical-backfill.md` — Recorded implementation of the single-part-only canonical policy, cleanup verification, and exact permanent retention settings.
- `session_logs/2026-12-21/n1d-03b-single-part-canonical-and-cleanup.md` — This session log.

## Validation

- [x] Pure archive & release unit suites (`pytest -q -W error tests/test_season_archive_local.py tests/test_season_archive_r2.py tests/test_season_archive_inventory.py tests/test_season_release.py`) → **`146 passed, 0 failed, 0 skipped`** (`23.98s`)
- [x] PostgreSQL release & archive suites (`DATABASE_URL="" PREVIEW_DATABASE_URL="" TEST_DATABASE_URL="" CFBD_API_KEY="" pytest -q -W error tests/test_season_release_postgres.py tests/test_season_archive_restore_pg.py tests/test_season_archive_backfill.py --junitxml=...`) → **`182 passed, 0 failed, 0 skipped`** (`85.68s`; `156` release + `24` restore + `2` backfill; `PG_ZERO_SKIP_CHECK: PASSED`)
- [x] Combined affected archive & PostgreSQL suites (`-W error`) → **`328 passed, 0 failed, 0 skipped`**
- [x] Full `make check` (`UV_PROJECT_ENVIRONMENT=... DATABASE_URL="" PREVIEW_DATABASE_URL="" TEST_DATABASE_URL="" CFBD_API_KEY="ci-placeholder" make check`, `6m24s`) → **`✅ All checks passed`** (`ruff format --check .`: `711 files already formatted`; `ruff check .`: clean; `contracts-check`: passed; `quality-check`: `32` checks `0` problems; `pytest tests -q -n 4`: `4,729 passed, 21 skipped` [unrelated shared-`TEST_DATABASE_URL` integration tests]; `mkdocs build --strict`: `3.88s`; `web lint`/`typecheck`/`test:publication` [`578 pass, 0 fail`]/`build`: passed; `noon-dispatch`: `14 pass, 0 fail`)
- [x] Live temporary-lock removal check (`412 PreconditionFailed`) + scoped abort of exact `5/5` rehearsal multiparts (`0` remaining bucket-wide; `COMPLETED_OBJECTS_UNTOUCHED: True`; `CANONICAL_EMPTY: True`)
- [x] Final `mkdocs build --strict` & `git diff --check`

## Amendments and Blockers

- **Owner-approved canonical single-part-only safeguard (2026-12-21):** Structurally prohibited multipart uploads in `mode="canonical"` (`CANONICAL_MAX_SINGLE_PART_BLOB_BYTES = 64 MiB`) and added whole-bundle compressed-size preflight validation in `create_prepared_archive()` before Step 1 remote writes, eliminating the Cloudflare R2 `AbortMultipartUpload -> 409 ObjectLockedByBucketPolicy` risk under Indefinite Bucket Lock.

## Handoff Notes

- **Resume at:** Owner configures the permanent Indefinite Bucket Lock rule on `cks-picks-cfb-archive` scoped strictly to `archives/season-releases/v1/`, provides non-secret rule confirmation for `n1d-03-retention-configuration.md`, and authorizes Phase 3 canonical backfill.
- **Watch out for:** Do NOT apply the Indefinite Bucket Lock bucket-wide (scope strictly to `archives/season-releases/v1/` so `rehearsal/` stays unlocked); verify `archives/season-releases/v1` remains empty (`0` objects, `0` incomplete multiparts) before Phase 3 `--dry-run` and pilot backfill.
