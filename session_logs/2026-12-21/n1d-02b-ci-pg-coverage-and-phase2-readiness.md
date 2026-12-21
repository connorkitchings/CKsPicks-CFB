# Session: N1d CI PostgreSQL Coverage Fix & Phase 2 Bucket Lock Readiness

## TL;DR

- **Worked On:** Fixed the CI coverage gap in `.github/workflows/ci.yml` for the new `N1c`/`N1d` disposable-PostgreSQL suites, validated all affected pure archive and PostgreSQL tests with `-W error`, audited the existing Bucket Lock `409` rehearsal implementation (`rehearsal.py`, `scripts/ops/rehearse_r2_archive.py`, `r2_store.py`), and prepared an exact step-by-step Cloudflare dashboard walkthrough for Phase 2 preparation.
- **Outcome:** `.github/workflows/ci.yml` now routes `tests/test_season_archive_restore_pg.py` and `tests/test_season_archive_backfill.py` out of `general` into `database`, verifies PostgreSQL 16 server binary discovery through both `tests.pg_harness.find_pg_bin()` and `cks_picks_cfb.season.archive.find_postgres_binaries()`, and enforces zero skipped tests across all three private PostgreSQL suites via `junit-database.xml`. All affected suites passed with `-W error`: **`136 passed, 0 failed, 0 skipped`** (pure archive/release unit suites) and **`182 passed, 0 failed, 0 skipped`** (PostgreSQL suites: `156` release + `24` restore + `2` backfill; **`318 passed, 0 failed, 0 skipped`** total).
- **Plan Contract:** [`docs/plans/2026-12-20/n1d-historical-backfill.md`](../../docs/plans/2026-12-20/n1d-historical-backfill.md)
- **Approval / Status:** `In Progress` — CI fix complete and committed locally on `infra/n1d-historical-backfill`; Phase 2 live Bucket Lock rehearsal and permanent retention remain separately gated pending owner Cloudflare setup and authorization.
- **Blockers:** `None` (external drive `CFB_MODEL_DATA_ROOT` remains unmounted, which does not block synthetic Phase 2 preparation; awaiting owner Cloudflare R2 setup and explicit Phase 2 authorization).
- **Next:** Owner verifies R2 lifecycle rules on `cks-picks-cfb-archive`, configures the temporary 1-day Bucket Lock rule on `rehearsal-locked/n1b/`, and authorizes live Phase 2 rehearsal execution.

**tags:** ["infrastructure", "ci", "postgres", "archive", "r2", "bucket-lock", "n1d"]

## Context and Decisions

- Worked exclusively inside `.worktrees/n1a-local-release-archive` on `infra/n1d-historical-backfill` (off `30869e33`), leaving `dev`, V6 research worktrees, live Neon, Cloudflare R2, and Production untouched.
- Confirmed `CFB_MODEL_DATA_ROOT` is configured in `.env` but currently unmounted (`MOUNTED: False`); expanded read-only scan of repository `artifacts/` confirmed zero additional complete 2026 prepared bundles and reconciled two empty `0`-file directories (`season-2026-6748dbf823f685a8f7de4cd8`, `season-2026-9265a0403f3d46c5d3ff0b1f`) in `artifacts/season/2026/preview/` with zero impact on the pinned Phase 1 inventory (`d5ff01cbb983a397d12d41b015cd65d2ba36b8893e2aed5135d2fb40507aa00c`).
- **Planning recommendations recorded (non-binding assumptions only):**
  - Preserve all 5 `NEON_PRUNE_BLOCKED` live Neon rows (`98cfabfd` Prod, `49d16064` Prev+Prod, `82cd9df4` Prev+Prod) untouched throughout `N1d`.
  - Prefer Option A (distinct `SERVING_ONLY_NON_PREPARED` snapshot under a separate prefix such as `archives/serving-snapshots/v1/` + owner waiver) for future `N2` planning.
  - Treat the unavailable external drive as non-blocking for synthetic Phase 2 rehearsal preparation.

## Work Completed

### 1. CI Workflow Correction (`.github/workflows/ci.yml`)

- Excluded `tests/test_season_archive_restore_pg.py` and `tests/test_season_archive_backfill.py` from the `general` job (`--ignore=...`).
- Included both files in the `database` job alongside `tests/test_season_release_postgres.py`.
- Updated `Require discoverable PostgreSQL 16 server binaries` in `database` to run with `PYTHONPATH=src:.` and assert both `tests.pg_harness.find_pg_bin() == Path("/usr/lib/postgresql/16/bin")` and `cks_picks_cfb.season.archive.find_postgres_binaries() == Path("/usr/lib/postgresql/16/bin")`.
- Added `Require executed archive and release PostgreSQL suites (zero skips)` immediately after `PostgreSQL integration tests` to parse `junit-database.xml` and fail CI if `tests.test_season_release_postgres`, `tests.test_season_archive_restore_pg`, or `tests.test_season_archive_backfill` has `0` executed tests or `> 0` skipped tests.

### 2. Bucket Lock Rehearsal Audit (`rehearsal.py`, `scripts/ops/rehearse_r2_archive.py`, `r2_store.py`)

| Audit Dimension | Verified Behavior | Findings / Outstanding Risks |
|---|---|---|
| **Prefix isolation & accidental canonical-write prevention** | `scripts/ops/rehearse_r2_archive.py` hardcodes `mode="rehearsal"`, rejects `/` and `..` in `--rehearsal-id` / `--locked-rehearsal-id`, and requires `--confirm-rehearsal`. `R2ArchiveConfig` enforces `re.fullmatch(r"rehearsal-locked/n1b/[a-z0-9][a-z0-9._-]{2,63}", prefix)` only when `allow_locked_rehearsal_prefix=True`, rejects `archives/...`, pins bucket `cks-picks-cfb-archive`, forbids lake credential/bucket overlap, and enforces distinct reader/writer tokens (`validate_reader_writer_pair`). `_run_locked_prefix_experiment()` re-asserts `mode="rehearsal"` and prefix `rehearsal-locked/n1b/`. | Passing `--locked-rehearsal-id ""` fails closed via `R2ArchiveConfig` regex (`ArchiveValidationError`, exit `1`) rather than argparse error `2` (safe, cosmetic only). |
| **Failure handling** | Cold-start empty-prefix check fails closed (`ArchiveConflictError`). Single-part and multipart probes fail closed with `ArchiveIntegrityError` if `412 PreconditionFailed` is returned instead of `409 ObjectLockedByBucketPolicy` (catching a missing or mis-scoped lock rule immediately). | (1) Single-part locked probe re-uploads *identical* sentinel bytes and verifies `conflicts_409_lock_count` rather than attempting a conflicting-payload write + independent readback check (acceptable since R2 rejects the write with `409`, though less strict than `_probe_conditional_put_412`). (2) The locked multipart probe asserts `multipart_aborts_succeeded > before_aborts` but does not explicitly assert `locked_metrics.multipart_aborts_unresolved == 0` in Python — verify `multipart_aborts_unresolved == 0` directly in `checks.bucket_lock_409_experiment.metrics` during Phase 2 receipt review. |
| **Cleanup** | `R2ArchiveStoreWriter._upload_blob_multipart()` calls `_abort_multipart_best_effort()` unconditionally in `finally:` when `not completed` (which stays `False` on `409 ObjectLockedByBucketPolicy`, ensuring `AbortMultipartUpload` always fires). Local temp directories (`tempfile.TemporaryDirectory` + per-call `0o700` scratch dirs) clean up in `finally:`. | Synthetic objects under `rehearsal-locked/n1b/<slug>` (~`5.5 MiB`) remain locked for 1 day (or until the owner deletes the temporary rule); the CLI also runs the full unlocked `rehearsal/n1b/<slug>` suite (~`11 MiB`) in the same invocation (~`16.5 MiB` total synthetic rehearsal footprint). |
| **Receipt completeness** | `RehearsalReport` records `locked_rehearsal_prefix`, `checks["bucket_lock_409_experiment"]` (`passed`, `prefix`, `single_part_409_observed`, `multipart_409_observed`, `multipart_abort_succeeded`, and full `metrics`), and `overall_passed` requires every executed check in `checks` (including `bucket_lock_409_experiment`) to pass. | `audit_archive_orphans()` and `peak_temp_staging_bytes` in the top-level receipt report on the unlocked `rehearsal/n1b/<slug>` prefix, not `rehearsal-locked/n1b/<slug>` (which holds only the 2 standalone probe objects). Always run the automated secret/path scan on `n1d-03-bucket-lock-rehearsal-receipt.json` before committing. |

### 3. Step-by-Step Cloudflare Dashboard Walkthrough (Phase 2 Preparation)

> **CRITICAL DISTINCTION — TEMPORARY vs. PERMANENT SETTINGS:**
> - **APPLY NOW (before Phase 2 rehearsal):** Step A (verify lifecycle rules) and Step B (**TEMPORARY** 1-day Bucket Lock rule scoped strictly to `rehearsal-locked/n1b/`).
> - **DO NOT APPLY YET:** Step C (**PERMANENT** Indefinite Bucket Lock rule on `archives/season-releases/v1/`). Apply Step C **only after** `n1d-03-bucket-lock-rehearsal-receipt.json` passes and confirms `409 ObjectLockedByBucketPolicy` + `AbortMultipartUpload` cleanup.

#### Step A — Verify Object Lifecycle Rules (`cks-picks-cfb-archive`)
1. Open the Cloudflare Dashboard → **R2 Object Storage** → **Overview**.
2. Click bucket **`cks-picks-cfb-archive`**.
3. Open the **Settings** tab and scroll to **Object lifecycle rules**.
4. Confirm an active rule exists with **Abort uploaded parts / Abort incomplete multipart uploads** set to **`7 days`** (bucket-wide or covering `archives/season-releases/v1/`, `rehearsal/`, and `rehearsal-locked/`). If missing, click **Add rule**, leave Prefix blank (bucket-wide), enable **Abort incomplete multipart uploads after 7 days**, and click **Save changes**.
5. Confirm **zero** lifecycle rules delete or expire objects matching `archives/season-releases/v1/` (or bucket-wide deletion).

#### Step B — Configure TEMPORARY 1-Day Rehearsal Bucket Lock (Apply Before Phase 2 Run)
1. Stay on **`cks-picks-cfb-archive`** → **Settings** → scroll to **Bucket lock rules**.
2. Click **Add rule**.
3. Set:
   - **Rule name:** `n1d-temp-rehearsal-lock-1d` (or similar clearly temporary name)
   - **Prefix:** `rehearsal-locked/n1b/` *(exact trailing slash; do NOT leave blank and do NOT enter `archives/` or `rehearsal/n1b/`)*
   - **Retention / Lock duration:** **Duration** = **`1 day`** *(NOT Indefinite)*
4. Click **Save changes** and verify the rule appears as enabled for prefix `rehearsal-locked/n1b/` with `1 day` retention.
5. **STOP HERE** and authorize Phase 2 live rehearsal execution (`scripts/ops/rehearse_r2_archive.py --confirm-rehearsal --locked-rehearsal-id <slug>`).

#### Step C — Configure PERMANENT Canonical Bucket Lock (**DO NOT APPLY UNTIL PHASE 2 REHEARSAL RECEIPT PASSES**)
1. Only after `session_logs/2026-12-20/n1d-03-bucket-lock-rehearsal-receipt.json` reports `overall_passed=true`, `bucket_lock_409_experiment.passed=true`, `single_part_409_observed=true`, `multipart_409_observed=true`, `multipart_abort_succeeded=true`, and `multipart_aborts_unresolved=0`:
2. In **`cks-picks-cfb-archive`** → **Settings** → **Bucket lock rules** → **Add rule**:
   - **Rule name:** `canonical-season-releases-v1-indefinite`
   - **Prefix:** `archives/season-releases/v1/` *(exact trailing slash; keeps `rehearsal/` unlocked)*
   - **Retention / Lock duration:** **Indefinite**
3. Click **Save changes** and record the non-secret rule metadata (rule name, exact prefix, retention mode, enabled date) for `n1d-03-retention-configuration.md`.
4. Optional hygiene after Phase 2 completes (or after 24 hours): under **Bucket lock rules**, click `...` → **Delete** on the temporary `n1d-temp-rehearsal-lock-1d` rule only (leaving `canonical-season-releases-v1-indefinite` intact).

## Files Modified

- `.github/workflows/ci.yml` — Excluded `test_season_archive_restore_pg.py` and `test_season_archive_backfill.py` from `general`, added both to `database`, asserted `cks_picks_cfb.season.archive.find_postgres_binaries()` alongside `tests.pg_harness.find_pg_bin()`, and added a post-pytest `junit-database.xml` zero-skip coverage gate.
- `docs/plans/2026-12-20/n1d-historical-backfill.md` — Recorded the CI PostgreSQL coverage fix and link to this session log under Handoff/amendments.
- `session_logs/2026-12-21/n1d-02b-ci-pg-coverage-and-phase2-readiness.md` — This session log.

## Validation

- [x] Workflow YAML & structural verification (`yaml.safe_load`, job step assertions, local `find_pg_bin()` == `find_postgres_binaries()` == `/opt/homebrew/bin`) → `CI_YAML_VALID: True`
- [x] Pure archive & release suites (`PYTHONPATH=src:. ../../.venv/bin/pytest -q -W error tests/test_season_archive_local.py tests/test_season_archive_r2.py tests/test_season_archive_inventory.py tests/test_season_release.py`) → **`136 passed, 0 failed, 0 skipped`** (`23.42s`)
- [x] PostgreSQL release & archive suites (`DATABASE_URL="" PREVIEW_DATABASE_URL="" TEST_DATABASE_URL="" CFBD_API_KEY="" PYTHONPATH=src:. ../../.venv/bin/pytest -q -W error tests/test_season_release_postgres.py tests/test_season_archive_restore_pg.py tests/test_season_archive_backfill.py --junitxml=/tmp/n1d-ci-junit-database.xml`) → **`182 passed, 0 failed, 0 skipped`** (`81.44s`; `test_season_release_postgres`: `156` passed / `0` failed / `0` skipped; `test_season_archive_restore_pg`: `24` passed / `0` failed / `0` skipped; `test_season_archive_backfill`: `2` passed / `0` failed / `0` skipped)
- [x] JUnit zero-skip verification script executed against `/tmp/n1d-ci-junit-database.xml` → **`JUNIT_ZERO_SKIP_CHECK: PASSED`** (temp XML deleted; `LEFTOVER_TMP: []`)
- [x] `ruff check .` (`All checks passed!`) and `ruff format --check .` (`711 files already formatted`)
- [x] `contracts/validation.py` (`Contracts validation passed.`) and `cks_picks_cfb.quality --verify-registry` (`{"checks": 32, "problems": []}`)
- [x] `mkdocs build --strict` (`Documentation built in 4.08 seconds`)
- [x] `git diff --check`

## Amendments and Blockers

- Mechanical amendment to `N1d` isolation scope: `.github/workflows/ci.yml` was updated under explicit owner/Codex direction after the readiness review identified that `test_season_archive_restore_pg.py` and `test_season_archive_backfill.py` were not wired into the `database` CI job. Zero production, R2, Neon, `dev`, or V6 files were touched.

## Handoff Notes

- **Resume at:** Owner completes Steps A and B of the Cloudflare dashboard walkthrough above and explicitly authorizes Phase 2 live Bucket Lock `409` rehearsal.
- **Watch out for:** Do NOT create the permanent Indefinite Bucket Lock rule on `archives/season-releases/v1/` until the temporary 1-day `rehearsal-locked/n1b/` rehearsal passes; do NOT run Phase 3 canonical backfill until the permanent lock is confirmed active; remember that because `.github/workflows/ci.yml` is in `PRE_PUSH_WEB_PATHS`, pushing `dev` after future integration will also run the web pre-push gate.
