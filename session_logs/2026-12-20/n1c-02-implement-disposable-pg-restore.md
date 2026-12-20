# Session: Implement N1c Phase 1 (Offline Disposable PostgreSQL Restoration & Serving-State Equivalence)

## TL;DR

- **Worked On:** Offline Phase 1 implementation (Tasks 1–4) of the approved `N1c` contract inside `.worktrees/n1a-local-release-archive` on stacked branch `infra/n1c-disposable-pg-restore` (off plan commit `c9e4a624`): surgical explicit-`projection_set` historical compatibility + public read-only `verify_release_readback()` in `season/release.py`, air-gapped socket-only `DisposablePgCluster`, end-to-end archive restoration and serving-state equivalence engine, strictly rehearsal-scoped CLI supporting both D4 scenarios, and comprehensive real-PostgreSQL + `FakeR2Client` fault-injection test suites.
- **Outcome:** Completed, adversarially reviewed, hardened, and validated all Phase 1 Tasks 1–4 strictly offline with zero live R2 calls, zero Neon access, and zero edits outside authorized `N1c` scope (`318 passed` in pure archive/season unit suites; `180 passed, 0 skipped` in real disposable-PostgreSQL suites after installing gitignored `web/node_modules`, with `24/24` passed in `tests/test_season_archive_restore_pg.py` and `156/156` passed in `tests/test_season_release_postgres.py` including all 18 web-dependent tests; all lint, format, contracts, quality registry, strict MkDocs, CLI help, and diff checks passing). Stopped before Task 5 live synthetic R2 rehearsal pending separate explicit owner authorization.
- **Plan Contract:** [`docs/plans/2026-12-20/n1c-disposable-pg-restore.md`](../../docs/plans/2026-12-20/n1c-disposable-pg-restore.md)
- **Approval / Status:** `In Progress` — Phase 1 (Tasks 1–4) complete and validated; Task 5 (live synthetic R2-to-disposable-PostgreSQL rehearsal, D4 Scenarios A + B) separately gated.
- **Blockers:** `None` (Task 5 intentionally gated on separate explicit owner authorization).
- **Next:** Owner reviews Phase 1 results and authorizes Task 5 live synthetic rehearsal (`scripts/ops/rehearse_r2_pg_restore.py --verify-existing-n1b-prefix rehearsal/n1b/20261220173425z-9e08cc5d --confirm-rehearsal`).

**tags:** ["implementation", "infrastructure", "archive", "postgres", "n1c"]

## Context and Decisions

- Worked exclusively inside `/Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.worktrees/n1a-local-release-archive` on stacked branch `infra/n1c-disposable-pg-restore` starting at `c9e4a624`, preserving `infra/n1a-local-release-archive` (`9acaa719`), `infra/n1b-r2-release-archive` (`e8766b88`), root `dev`, and Claude's V6 research untouched.
- Preserved every `N1a`/`N1b` invariant: static `ArchiveManifest.capabilities` remain strictly `N1A_CAPABILITIES` (`EXACT_PREPARED_PRESERVATION`, `SERVING_PAYLOAD_VERIFIED`); runtime PostgreSQL restoration and serving-state equivalence are reported exclusively in `ArchiveRestoreReport` (`DISPOSABLE_PG_RESTORATION_VERIFIED`, `SERVING_STATE_READBACK_EQUIVALENT`).
- Preserved strict operational staging validation: `stage_release(..., projection_set=None)` and `projection_set="resume_v2"` unconditionally refuse all non-`resume_v2` sets (`core_v1`, `charts_v1`, `charts_v2`, `charts_v3`, `resume_v1`) and missing migration `0029` columns (`off_success_ot_n`, `off_success_ot_sum`), backed by unit and real-PostgreSQL regression tests.

## Work Completed

- **Task 1 (`src/cks_picks_cfb/season/release.py`, `tests/test_season_release.py`):**
  - Added public read-only `verify_release_readback(conn, *, release_id, environment, expected_projection_checks=None, require_read_only=True)` reusing `_release()` and `_readback()`.
  - Extended explicit-`projection_set` historical staging (`projection_set is not None`) to verify `sha256(revision_raw)` unconditionally, run `_bind_yardage_evidence()` iff `"chart_yardage_recomputed" in prepare_names`, scope `_check_chart_scope()` to the declared set's chart tables, and (only for `projection_set != STAGING_PROJECTION_SET`) accept uniform omission of `POST_STAGING_NULLABLE_COLUMNS[base]` keys (pre-`0029` `team_game_stats`) while inserting SQL `NULL` so `_readback()` verifies the exact original pre-`0029` `projection_checks` hash.
  - Added unit regression tests covering operational default refusal, missing `0029` column refusal, all 8 historical/current projection-set shapes, bad `revision_raw` on `core_v1`, mixed/partial `0029` rejection, and `verify_release_readback()` read-only/environment/drift guards.
- **Task 2 (`errors.py`, `r2_store.py`, `verifier.py`, `pg_disposable.py`):**
  - Added `ArchiveRestoreError`, `ArchiveRestoreClusterError`, `PgBinaryNotFoundError`, `ArchiveRestoreSchemaError`, `ArchiveRestoreStageError`, and `ArchiveRestoreEquivalenceError`.
  - Widened `_REHEARSAL_PREFIX_RE` and `_LOCKED_REHEARSAL_PREFIX_RE` in `r2_store.py` from `n1b` to `n1[bc]` while keeping `archives/...` unreachable in `mode="rehearsal"`.
  - Added `resolve_release_binding()` in `verifier.py` cross-validating `ReleaseBindingRecord` against `ScientificIdentityClaim`, `BundleRegistrationRecord`, and optional `TrustedArchiveAnchor`.
  - Implemented `find_postgres_binaries()` and `DisposablePgCluster` (`listen_addresses=''`, private `0o700` `cluster_root` and short `<= 80`-byte `socket_dir`, `unix_socket_permissions=0700`, stripped ambient `PG*`/`*DATABASE_URL*`, server-side disposable provenance checks + database comment sentinel, live-equivalent roles `cks_owner`/`cks_preview_pipeline`/`cks_prod_pipeline`/`cks_web_reader`, canonical `apply_migrations()` bootstrap, full migration/trigger/ACL catalog audit, template DB cloning, and unconditional `stop()` + `atexit` teardown).
- **Task 3 (`restore.py`, `scripts/ops/rehearse_r2_pg_restore.py`, `__init__.py`):**
  - Implemented `restore_archive_bundle_to_disposable_pg()`, `verify_restored_serving_state()`, `verify_multi_release_lifecycle_in_disposable_pg()`, and `run_r2_pg_restore_rehearsal()` supporting both D4 Scenario A (read-only cross-session restore of an existing `rehearsal/n1b/<slug>` prefix anchored against deterministic fixtures + external `N1b` receipt) and Scenario B (cold-start 8-shape multi-era matrix + Production activation with disposable read-only Preview proof + multi-era `core_v1` -> pre-`0029` `resume_v1` -> `resume_v2` upgrade and `cks_owner` rollback round-trip + `audit_archive_orphans`).
  - Implemented strictly rehearsal-scoped CLI `scripts/ops/rehearse_r2_pg_restore.py` (structurally incapable of targeting `archives/season-releases/v1` or external databases) and exported all `N1c` symbols in `__init__.py`.
- **Task 4 (`tests/test_season_archive_restore_pg.py`, `tests/test_season_archive_r2.py`):**
  - Built 24 real-PostgreSQL + `FakeR2Client` tests verifying all 8 projection-set shapes (including 18-file and 19-file `resume_v2`), all 3 locators (`bundle_id`, `(season, run_id)`, `(environment, release_id)` binding), `ReadOnlyArchiveStore(LocalArchiveStore)`, Preview & Production stage-only/activated restores, multi-era upgrade + owner rollback round-trip, real-PostgreSQL operational & explicit `charts_v3` pre-`0029` staging protection regressions, ambient `DATABASE_URL`/`PG*`/R2 secret sanitization, writer-handle rejection, unanchored/mismatched-anchor refusals, corrupt Parquet/truncated stream/TOCTOU manifest swap/tampered binding/uncommitted bundle rejection, missing `0030` migration refusal, post-stage single-cell corruption detection (`season_release_games` and `public.prediction_runs`), crash teardown verification (dead postmaster PID + deleted dirs), and full offline D4 Scenarios A + B harness & CLI (both modes + namespace/tamper refusals) verification.
- **Final Review Hardening (`release.py`, `verifier.py`, `pg_disposable.py`, `restore.py`, `rehearse_r2_pg_restore.py`, tests):**
  - Scoped `POST_STAGING_NULLABLE_COLUMNS` strictly to pre-`0030` sets (`charts_v1`, `charts_v2`, `resume_v1`) so explicit `charts_v3` and `resume_v2` refuse missing `0029` columns; fixed omitted-key `Jsonb` NULL insertion and partial chart-table guards in `season/release.py`.
  - Closed TOCTOU gaps in `extract_archive_bundle()` (re-read manifest SHA-256 pinned to `report.archive_manifest_sha256`) and `_build_n1b_cross_session_anchor()` (single manifest fetch + 11 deterministic invariant checks); tightened `resolve_run_bundle()` and `resolve_release_binding()` cross-checks; enforced `rehearsal/n1b/` vs `rehearsal/n1c/` prefix separation and rejected empty `--rehearsal-id`.
  - Hardened `DisposablePgCluster`: allowlist-only `_sanitized_pg_env()`, thread-safe `_PG_ENV_LOCK` `_stripped_pg_env()`, `weakref.finalize` + chained `SIGTERM` teardown, `postmaster.pid` line-2 `data_dir` verification before `SIGKILL`, `pg_ctl stop` `timeout=35`, accurate re-entrant `stop()`, and fail-closed cleanup + clean `orphan_report` + Scenario A/B `cluster_teardown_verified`.
  - Hardened serving-state verification: writable `cks_web_reader` ACL probe catching only `InsufficientPrivilege`, `activated_at` check in `_check_web_release_context_sql()`, `season_releases` identity/digest + `season_release_history` readback assertions, owner `DELETE` trigger probe, and typed PG schema error classification.
  - Installed gitignored worktree `web/node_modules` (`npm ci --prefix web`) so all 18 previously skipped web-dependent PostgreSQL tests run and pass (`0 skipped`).

## Files Modified

- `src/cks_picks_cfb/season/release.py` — Explicit historical `projection_set` compatibility and public read-only `verify_release_readback()`.
- `src/cks_picks_cfb/season/archive/errors.py` — Typed `N1c` restoration exception hierarchy.
- `src/cks_picks_cfb/season/archive/r2_store.py` — Rehearsal namespace regex widened to `n1[bc]` (canonical still forbidden).
- `src/cks_picks_cfb/season/archive/verifier.py` — `resolve_release_binding()` cross-validating bindings against run registrations and anchors.
- `src/cks_picks_cfb/season/archive/pg_disposable.py` — New air-gapped socket-only `DisposablePgCluster`, binary discovery, role/migration bootstrap, catalog audit, and guaranteed teardown.
- `src/cks_picks_cfb/season/archive/restore.py` — New restoration engine, read-only serving-state equivalence verifier, multi-release lifecycle verifier, and D4 rehearsal runner.
- `src/cks_picks_cfb/season/archive/__init__.py` — Public exports for `N1c`.
- `scripts/ops/rehearse_r2_pg_restore.py` — New strictly rehearsal-scoped N1c CLI (D4 Scenarios A & B).
- `tests/test_season_release.py` — Strict operational protection, explicit historical staging, and `verify_release_readback()` unit tests.
- `tests/test_season_archive_r2.py` — Added `rehearsal/n1c/<slug>` namespace isolation assertion.
- `tests/test_season_archive_restore_pg.py` — New 22-test real disposable-PostgreSQL + `FakeR2Client` restoration and fault-injection suite.
- `docs/plans/2026-12-20/n1c-disposable-pg-restore.md` — Recorded Phase 1 completion status, validation results, mechanical notes, and remaining Task 5 gate.
- `session_logs/2026-12-20/n1c-02-implement-disposable-pg-restore.md` — This implementation session log.

## Validation

- [x] `PYTHONPATH=src:. ../../.venv/bin/pytest -q tests/test_season_archive_local.py tests/test_season_archive_r2.py tests/test_season_verification.py tests/test_season_projection_common.py tests/test_season_release.py` (`318 passed in 40.34s`, sandboxed)
- [x] `DATABASE_URL="" PREVIEW_DATABASE_URL="" TEST_DATABASE_URL="" CFBD_API_KEY="" PYTHONPATH=src:. ../../.venv/bin/pytest -q tests/test_season_archive_restore_pg.py tests/test_season_release_postgres.py` (`180 passed, 0 skipped in 110.20s`, offline local socket-only Postgres outside macOS Seatbelt `shmget` restriction; `24/24` passed in `test_season_archive_restore_pg.py`, `156/156` passed in `test_season_release_postgres.py` including all 18 web-dependent tests)
- [x] `../../.venv/bin/ruff check ...` (`All checks passed!`)
- [x] `../../.venv/bin/ruff format --check ...` (`All files formatted cleanly`)
- [x] `PYTHONPATH=src:. ../../.venv/bin/python contracts/validation.py` (`Contracts validation passed.`)
- [x] `PYTHONPATH=src:. ../../.venv/bin/python -m cks_picks_cfb.quality --verify-registry` (`{"checks": 32, "problems": []}`)
- [x] `../../.venv/bin/mkdocs build --strict -d /tmp/n1c-mkdocs-check` (`Documentation built cleanly`)
- [x] `PYTHONPATH=src:. ../../.venv/bin/python scripts/ops/rehearse_r2_pg_restore.py --help` (clean exit `0`)
- [x] `git diff --check` and `git status --short` (clean tree, zero unauthorized edits, zero leftover `/tmp/cks-pg-*` or `/tmp/cfb-disposable-pg-*` dirs)

## Amendments and Blockers

- **Mechanical notes (zero material amendments):** Added optional `post_stage_hook` on `restore_archive_bundle_to_disposable_pg()` for deterministic fault-injection testing of post-stage DB corruption and crash teardown; verified `tables_complete` catches mixed `0029` rows while uniform single-column `off_success_ot_n` omission exercises `stage_release()`'s column-set guard directly.
- **Gate:** Stopped before Task 5 live synthetic R2 rehearsal pending separate explicit owner authorization.

## Handoff Notes

- **Resume at:** Owner reviews Phase 1 validation results and explicitly authorizes Task 5 live synthetic R2-to-disposable-PostgreSQL rehearsal against `cks-picks-cfb-archive` (`--verify-existing-n1b-prefix rehearsal/n1b/20261220173425z-9e08cc5d --confirm-rehearsal`).
- **Watch out for:** Keep optional Bucket Lock `409` experiment deferred; do not run historical 2026 backfills (`N1d`), touch Neon, modify `dev`/other worktrees, merge, or push.
