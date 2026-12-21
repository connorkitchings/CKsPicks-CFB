# N1c: Isolated Disposable PostgreSQL Restoration and Serving-State Equivalence

- **Status:** Implemented — Phase 1 offline Tasks 1–4 + final review hardening (`59a33e8d`) and Task 5 live synthetic R2-to-disposable-PostgreSQL rehearsal (D4 Scenarios A + B) complete and validated
- **Created:** 2026-12-20
- **Planner:** Sol
- **Approval source:** Owner approved D1–D3 as recommended and both D4 Task 5 rehearsal scenarios (with live Task 5 execution separately gated), strict operational release validation with regression tests, and contract persistence in chat on 2026-12-20; owner explicitly authorized Task 5 live synthetic execution on 2026-12-20.
- **Implementation log:** `session_logs/2026-12-20/n1c-02-implement-disposable-pg-restore.md` (offline Phase 1 & review hardening); `session_logs/2026-12-20/n1c-03-live-restore-rehearsal.md` (Task 5 live synthetic R2 rehearsal + receipts `n1c-03-live-rehearsal-scenario-a-receipt.json` and `n1c-03-live-rehearsal-scenario-b-receipt.json`); planning log at `session_logs/2026-12-20/n1c-01-plan-disposable-pg-restore.md`
- **Commit policy:** Separate plan commit on stacked branch `infra/n1c-disposable-pg-restore` (created off `e8766b88` inside `.worktrees/n1a-local-release-archive`, preserving `infra/n1a-local-release-archive` at `9acaa719` and `infra/n1b-r2-release-archive` at `e8766b88`) before implementation; commit offline implementation locally on `infra/n1c-disposable-pg-restore` as tasks complete. Do not merge into `dev` while concurrent V6 research is active; do not push.

## Goal and acceptance

Build a fail-closed, air-gapped, socket-only disposable PostgreSQL restoration and serving-state equivalence engine (`src/cks_picks_cfb/season/archive/pg_disposable.py` and `restore.py`, a surgical backward-compatible extension to `src/cks_picks_cfb/season/release.py`, and a strictly rehearsal-scoped CLI `scripts/ops/rehearse_r2_pg_restore.py`) proving that archived season-release bundles fetched via a read-only `ArchiveStoreReader` (`R2ArchiveStoreReader` or `ReadOnlyArchiveStore`) reconstruct an operable PostgreSQL serving state equivalent to what Neon serves and `cks_picks_cfb.season.release` verifies.

`N1c` is the third bounded increment of the infrastructure `N1`/`N2` roadmap:

- `N1a`: Local archive construction, identity, verification, and recovery ([contract](../2026-12-19/n1a-local-release-archive.md), Implemented at `9acaa719`).
- `N1b`: Cloudflare R2 archive transport and immutable publication rehearsal ([contract](n1b-r2-release-archive-transport.md), Implemented at `e8766b88`, live synthetic rehearsal 13/13 checks passed).
- `N1c`: Isolated disposable PostgreSQL restoration and serving-state equivalence (this contract).
- `N1d`: Historical 2026 release inventory and canonical R2 backfill.
- `N1e`: Weekly automation archive integration.
- `N2`: Storage residency, retention, and supported Neon release pruning.

**Capability boundary (strictly preserved):**

- Static `bundles/<bundle_id>/archive-manifest.json` files MUST keep `capabilities = ["EXACT_PREPARED_PRESERVATION", "SERVING_PAYLOAD_VERIFIED"]` (`N1A_CAPABILITIES`). Restoration and serving-state equivalence are runtime properties proven against a concrete schema version and reported exclusively in `ArchiveRestoreReport` (`DISPOSABLE_PG_RESTORATION_VERIFIED`, `SERVING_STATE_READBACK_EQUIVALENT`), never self-asserted inside static object manifests.
- `N1c` does **not** perform historical 2026 backfills (`N1d`), does **not** run the deferred Bucket Lock `409` experiment, does **not** modify live Neon databases or production infrastructure, and does **not** authorize Neon release pruning (`N2`).

**Offline implementation (Phase 1, Tasks 1–4) is complete only when every item below holds:**

1. **Zero cloud, Neon, or V6 research mutations:** Zero live R2 network calls, zero Neon connections, zero edits to `dev`, Claude's V6 research worktrees, `infra/n1a-local-release-archive`, `infra/n1b-r2-release-archive`, `docs/status.md`, `docs/plans/index.md`, `mkdocs.yml`, `Makefile`, `pyproject.toml`, `.github/workflows/ci.yml`, `contracts/`, or production modules outside the explicitly listed `N1c` files.
2. **Strict operational release validation preserved + canonical historical-set compatibility (Task 1 — D1):**
   - `stage_release(..., projection_set=None)` (the sole operational staging path invoked by `scripts/pipeline/run_season.py release`) and `stage_release(..., projection_set="resume_v2")` remain **100% unchanged and strict**: every older projection set (`core_v1`, `charts_v1`, `charts_v2`, `charts_v3`, `resume_v1`), partial payload, forged check, missing `chart_yardage_recomputed`, and missing `0029` column (`off_success_ot_n`, `off_success_ot_sum`) is unconditionally refused, backed by dedicated regression tests in `tests/test_season_release.py` and `tests/test_season_archive_restore_pg.py`.
   - When an explicit historical `projection_set` is passed (`projection_set is not None`), `season/release.py` validates `sha256(revision_raw) == manifest["revision_manifest_sha256"]` unconditionally, binds yardage evidence iff `"chart_yardage_recomputed" in prepare_names`, scopes `_check_chart_scope()` to the tables belonging to that projection set, and (for `projection_set != STAGING_PROJECTION_SET` only) accepts uniform omission of `POST_STAGING_NULLABLE_COLUMNS[base]` keys (pre-`0029` `team_game_stats`), inserting SQL `NULL` so `_readback()` verifies the exact original pre-`0029` `projection_checks` digest.
   - Public `verify_release_readback(conn, *, release_id, environment, expected_projection_checks=None, require_read_only=True)` reuses `_release()` and `_readback()` directly without duplicating readback or normalization logic.
3. **Air-gapped, socket-only disposable PostgreSQL cluster with live-equivalent roles & migrations (Task 2):**
   - `DisposablePgCluster` never accepts a `DATABASE_URL`, `PREVIEW_DATABASE_URL`, `TEST_DATABASE_URL`, or TCP `host:port`.
   - Runs `initdb --auth=trust --no-sync --encoding=UTF8 --locale=C` and `pg_ctl` with `listen_addresses=''`, private `0o700` `cluster_root` and short `0o700` `socket_dir` (`<= 80` bytes on macOS), `unix_socket_permissions=0700`, and stripped ambient `PG*` / `*DATABASE_URL*` environment variables.
   - Enforces server-side disposable provenance (`inet_server_addr() IS NULL`, `listen_addresses == ''`, resolved `data_directory` and `unix_socket_directories`, and per-database comment sentinel `cks_disposable_pg_v1:<cluster_id>`).
   - Bootstraps non-superuser `cks_owner`, group roles (`cks_web`, `cks_pipeline`, `cks_migrator`, `cks_release_authorizer`), and login roles (`cks_preview_pipeline`, `cks_prod_pipeline`, `cks_web_reader`), applies `contracts/schema.sql` + `contracts/migrations/0002..0030` via `cks_picks_cfb.db.migrations.apply_migrations()`, and audits `schema_migrations` checksums, all non-internal immutability triggers (`tgenabled = 'O'`), and role ACL separation.
   - Guarantees unconditional teardown (`pg_ctl -m immediate stop` + `SIGKILL` fallback + full removal of `cluster_root` and `socket_dir` + `atexit` safety net).
4. **End-to-end archive restoration and serving-state equivalence engine (Task 3):**
   - Rejects any writer-capable handle (`isinstance(reader, ArchiveStoreWriter)`), requires `TrustedArchiveAnchor` by default (`allow_unanchored=False`), resolves by `bundle_id`, `(season, run_id)`, or `(environment, release_id)` (`resolve_release_binding`), and verifies/extracts **all 18 or 19 bundle artifacts** into a private `0o700` temp directory before touching PostgreSQL.
   - Stages and activates via real `season/release.py` (`stage_release`, `activate_release`, including a disposable read-only Preview database proof when `environment == "production"` and `activate=True`, plus multi-release `rollback_release` round-trip verification).
   - Independently verifies serving-state equivalence over a fresh server-enforced read-only `cks_web_reader` session (`default_transaction_read_only=on`): `release.verify_release_readback()`, `db_readback["readback_sha256"] == archive_manifest.projection_checks_sha256` (and `== activation_receipt["readback_sha256"]` / `binding.projection_checks_sha256`), `public.prediction_runs` selection parity, zero rows in unpopulated `season_release_*` tables, web active-release `chart_set` resolution parity, logical `season-run:` URI verification, and rolled-back negative privilege/immutability checks.
   - Emits a secret-free, local-path-free `ArchiveRestoreReport` JSON receipt confirming `cluster_cleaned_up=True`.
5. **Strictly rehearsal-scoped CLI and comprehensive offline + disposable-PG validation (Tasks 3 & 4):**
   - `r2_store.py` widens rehearsal namespace regex from `n1b` to `n1[bc]` while unconditionally blocking `archives/...` in `mode="rehearsal"`.
   - `scripts/ops/rehearse_r2_pg_restore.py` is structurally hardcoded to `mode="rehearsal"` and local `DisposablePgCluster`, supporting both `--verify-existing-n1b-prefix` (read-only R2 check against `rehearsal/n1b/<slug>`) and `--confirm-rehearsal` (full 8-shape multi-era matrix under `rehearsal/n1c/<slug>`).
   - All pure unit tests, `tests/test_season_archive_restore_pg.py`, `tests/test_season_release_postgres.py`, Ruff, `contracts/validation.py`, quality registry, strict MkDocs, and `git diff --check` pass cleanly offline.
6. **Live synthetic R2-to-PG rehearsal remains separately gated (Task 5):** Zero live R2 requests execute in Phase 1; Task 5 runs only after Phase 1 passes and the owner issues separate live execution authorization.

## Baseline and constraints

- **Inspected baseline:** Commit `e8766b88` (`infra/n1b-r2-release-archive`) in isolated worktree `.worktrees/n1a-local-release-archive`. New stacked branch `infra/n1c-disposable-pg-restore` created directly off `e8766b88` (preserving `infra/n1a-local-release-archive` at `9acaa719` and `infra/n1b-r2-release-archive` at `e8766b88`).
- **N1b blocker review outcome:** Zero blocking defects in `N1a` or `N1b` (`49 passed` in `test_season_archive_local.py` + `test_season_archive_r2.py`; live Task 5 passed 13/13 checks). Two verified codebase facts inform `N1c`:
  1. `r2_store.py` line 108 restricts `mode="rehearsal"` to `rehearsal/n1b/<slug>`; widening to `rehearsal/n1[bc]/<slug>` enables clean `N1c` rehearsal namespaces while preserving read-only access to `rehearsal/n1b/20261220173425z-9e08cc5d`.
  2. `ArchiveManifest.projection_checks_sha256` (`manifest.canonical(projection_checks)`) is already bit-for-bit identical to `season/release.py:_activate()`'s `readback_sha256` (`season_release_history.readback_sha256`), requiring zero digest translation.
- **Parallel-agent isolation:** Main worktree (`dev` at `af36672f`) and V6 worktrees hold active independent V6/CFP work. `git diff f885c677..dev` confirmed zero changes on `dev` to `contracts/schema.sql`, `contracts/migrations/*`, `contracts/projection_sets.json`, `src/cks_picks_cfb/season/release.py`, `verification.py`, `projection_common.py`, or `src/cks_picks_cfb/db/migrations.py`. Do not touch the main worktree, any other worktree, `docs/status.md`, `docs/plans/index.md`, `mkdocs.yml`, `Makefile`, `pyproject.toml`, `.github/workflows/ci.yml`, or `contracts/`.
- **Local PostgreSQL & macOS sandbox constraint:** Local Homebrew provides PostgreSQL `14.25` (`/opt/homebrew/bin/{initdb,pg_ctl,postgres,psql}`). Because PostgreSQL `initdb` creates a 56-byte System V `shmget()` postmaster interlock segment even when `listen_addresses=''`, macOS Seatbelt blocks `initdb` (`shmget: Operation not permitted`) inside a default agent CLI sandbox. In Phase 1 validation, run pure tests/lint/contracts/docs inside the sandbox, and execute the local offline disposable-PostgreSQL pytest commands (`test_season_archive_restore_pg.py`, `test_season_release_postgres.py`) outside the sandbox with `DATABASE_URL="" PREVIEW_DATABASE_URL="" TEST_DATABASE_URL="" CFBD_API_KEY=""` (cluster uses `listen_addresses=''` + private `0o700` Unix socket only; zero network traffic).
- **Deferred scope:** Optional Cloudflare R2 Bucket Lock `409` experiment remains deferred; historical 2026 backfill (`N1d`), weekly automation integration (`N1e`), and Neon release pruning (`N2`) remain out of scope.

### Architectural specifications

#### 1. Surgical `season/release.py` historical-set & readback extension (D1)

- **Strict operational invariant (must never relax):**
  - Whenever `projection_set is None` (used by `scripts/pipeline/run_season.py release`) OR `projection_set == STAGING_PROJECTION_SET` (`"resume_v2"`):
    - `_require_staging_set` enforces exact `PROJECTION_SETS["resume_v2"]` tables.
    - `validate_candidate` requires all `REQUIRED_PROJECTION_CHECKS | REQUIRED_PREPARE_CHECKS` (including `chart_yardage_recomputed` and `team_epa_reconciliation`) and runs `_bind_yardage_evidence`.
    - `_check_chart_scope` requires `team_season_roster`, `team_game_stats`, `team_game_yardage`, `team_game_epa`, `team_epa_snapshots`, and zero PPA rows (`ppa_problems`).
    - `stage_release` enforces exact column set equality `set(row) == set(schemas[base][0])` on every table (including mandatory `off_success_ot_n` and `off_success_ot_sum` on `team_game_stats`).
- **Explicit historical `projection_set` support (`projection_set is not None`):**
  1. In `validate_candidate()`: always assert `_sha(revision_raw) == manifest["revision_manifest_sha256"]` before checking `"chart_yardage_recomputed" in prepare_names`; invoke `_bind_yardage_evidence(checks, digests, manifest, revision_raw)` iff `"chart_yardage_recomputed" in prepare_names` (so `core_v1` and `charts_v1` validate cleanly while still binding `revision_raw` bytes).
  2. In `_check_chart_scope(projections, active_week)`: return immediately if `"team_season_roster" not in projections` (`core_v1`); require `team_season_roster` and (when `active_week > 0`) `team_game_stats`; require `team_game_yardage` when `active_week > 0` iff `"team_game_yardage" in projections` (`charts_v2`, `charts_v3`, `resume_v1`, `resume_v2`); preserve all `team_adjusted_epa` / `team_game_epa` / `team_epa_snapshots` / `ppa_problems` checks unchanged.
  3. In `stage_release()` column validation & `INSERT`: only when `projection_set is not None and projection_set != STAGING_PROJECTION_SET`, compute `legacy_nullable = set(POST_STAGING_NULLABLE_COLUMNS.get(base, ())) & schema_cols`. Require all rows in `projections[base]` to share one uniform key set equal to either `schema_cols` (post-`0029`) or `schema_cols - legacy_nullable` (pre-`0029`, e.g. `team_game_stats` lacking `off_success_ot_n` / `off_success_ot_sum`). On `INSERT`, emit `row.get(k)` (`None` $\rightarrow$ SQL `NULL`) for omitted `legacy_nullable` columns while `checks = {base: projection_check(rows) ...}` preserves the exact pre-`0029` hash verified immediately by `_readback(cur, release_id, checks, environment)`.
- **Public read-only verifier `verify_release_readback()`:**
  - Signature: `verify_release_readback(conn, *, release_id: str, environment: str, expected_projection_checks: Mapping[str, Any] | None = None, require_read_only: bool = True) -> dict[str, Any]`.
  - When `require_read_only=True`, asserts `_server_read_only(cur)` (`default_transaction_read_only == 'on'` and `transaction_read_only == 'on'`).
  - Reads `season_releases` via `_release(cur, release_id, for_update=False)`, checks `environment`, verifies `recognized_projection_set(row["projection_checks"])`, checks `expected_projection_checks` if provided, invokes `_readback(cur, release_id, row["projection_checks"], environment)`, computes `readback_sha256 = _sha(json.dumps(verified, sort_keys=True, separators=(",", ":")).encode())`, and returns metadata + `projection_set` + `projection_checks` + `readback_sha256` + `table_row_counts`.

#### 2. Air-gapped disposable PostgreSQL cluster (`pg_disposable.py`)

- **Zero external target surface:** No `database_url`, `host`, or `port` parameter exists anywhere on `DisposablePgCluster` or `restore_archive_bundle_to_disposable_pg`.
- **Binary discovery:** `find_postgres_binaries(explicit_bin_dir: Path | None = None) -> Path` checks `explicit_bin_dir`, `shutil.which("initdb")`, Homebrew `/opt/homebrew/opt/postgresql@{17,16,15,14}/bin`, `/opt/homebrew/bin`, `/usr/local/opt/postgresql@{17,16,15,14}/bin`, and Linux `/usr/lib/postgresql/{17,16,15,14}/bin`; verifies `initdb`, `pg_ctl`, and `postgres` exist and are executable regular files, raising `PgBinaryNotFoundError` otherwise.
- **Process & socket isolation:**
  - Private `0o700` `cluster_root` and private `0o700` `socket_dir` (`len(str(socket_dir)) <= 80` for macOS `sockaddr_un.sun_path` limit), validated with `open_nofollow_dir`, `(st_mode & 0o777) == 0o700`, and `st_uid == os.getuid()`.
  - Sanitized environment strips `PGHOST`, `PGHOSTADDR`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGPASSFILE`, `PGSERVICE`, `PGSERVICEFILE`, `PGDATABASE`, `PGOPTIONS`, `PGSSLMODE`, `PGREQUIRESSL`, `DATABASE_URL`, `PREVIEW_DATABASE_URL`, `TEST_DATABASE_URL`, and `TEST_DATABASE_URL_TARGET` from `initdb`/`pg_ctl` subprocesses and uses explicit `psycopg.conninfo.make_conninfo(host=str(socket_dir), port=5432, dbname=dbname, user=user, sslmode="disable", options=...)`.
  - Starts PostgreSQL with `-c listen_addresses='' -c unix_socket_directories='<socket_dir>' -c unix_socket_permissions=0700 -p 5432 -c fsync=off -c synchronous_commit=off -c full_page_writes=off -c max_connections=40`.
  - **Server-side provenance check (`assert_disposable_connection`):**
    - Superuser startup check asserts `inet_server_addr() IS NULL`, `current_setting('listen_addresses') == ''`, `Path(current_setting('data_directory')).resolve() == data_dir.resolve()`, and `Path(current_setting('unix_socket_directories')).resolve() == socket_dir.resolve()`.
    - Every created database carries `COMMENT ON DATABASE <db> IS 'cks_disposable_pg_v1:<cluster_id>'`; every non-superuser connection verifies `inet_server_addr() IS NULL`, `listen_addresses == ''`, `conn.info.host == str(socket_dir)`, and matching `pg_catalog.shobj_description(oid, 'pg_database')` before issuing any query.
- **Live-equivalent roles, migrations & catalog audit:**
  - Provisions `cks_owner` (`LOGIN CREATEDB`, non-superuser), group roles `cks_web`, `cks_pipeline`, `cks_migrator`, `cks_release_authorizer` (`NOLOGIN`), and login roles `cks_preview_pipeline` (`IN ROLE cks_pipeline`), `cks_prod_pipeline` (`IN ROLE cks_pipeline`), `cks_web_reader` (`IN ROLE cks_web`).
  - Creates template database `tpl_disposable_head` owned by `cks_owner` and runs `cks_picks_cfb.db.migrations.apply_migrations(conninfo("tpl_disposable_head", "cks_owner"), migrations_dir)` (default `contracts/migrations`, loading `contracts/schema.sql` + `0002..0030`).
  - `verify_migrated_catalog` asserts:
    1. Every migration in `discover_migrations(migrations_dir)` is recorded in `schema_migrations` with exact matching SHA-256 checksum (plus `0000` `schema_snapshot`).
    2. All 25 `season_release_<base>` tables across `release.PROJECTION_KEYS` plus `season_releases`, `season_release_policies`, `season_release_history`, and `prediction_runs` exist.
    3. Every non-internal immutability trigger (`immutable_projection` on every `season_release_<base>`, `season_release_transition` on `season_releases`, `season_release_history_immutable` on `season_release_history`) exists with `tgenabled = 'O'`.
    4. Privilege separation holds (`cks_pipeline` has no `UPDATE`/`DELETE` on `season_releases`, `season_release_policies`, `season_release_history`, or `season_release_*`; `cks_web` has no write grants and no `SELECT` on `season_release_policies` or `season_release_history`).
  - Clones per-restoration databases from `tpl_disposable_head` (`CREATE DATABASE <name> OWNER cks_owner TEMPLATE tpl_disposable_head`) so every restoration starts from an identical, isolated empty migrated database.
- **Deterministic teardown:** `stop()` is idempotent and wired to `__exit__` + `atexit`: `pg_ctl -D <data_dir> -m immediate -w -t 30 stop` $\rightarrow$ `SIGKILL` fallback on `postmaster.pid` $\rightarrow$ `shutil.rmtree` on `cluster_root` and `socket_dir` $\rightarrow$ assertion that neither directory exists and postmaster PID is not running.

#### 3. Archive resolution, restoration & serving-state equivalence (`verifier.py`, `restore.py`)

- **Strict read-only resolution (`resolve_release_binding` + `restore_archive_bundle_to_disposable_pg`):**
  - `restore_archive_bundle_to_disposable_pg` rejects `isinstance(reader, ArchiveStoreWriter)` immediately with `ArchiveValidationError`.
  - Accepts exactly one target locator: `bundle_id`, `(season, run_id)`, or `(environment, release_id)` (resolved via new `resolve_release_binding(reader, environment, release_id, anchor=anchor)` in `verifier.py`, which validates `ReleaseBindingRecord` against `BundleRegistrationRecord`, `ScientificIdentityClaim`, and any supplied `TrustedArchiveAnchor`).
  - Enforces `anchor is not None or allow_unanchored` (default `allow_unanchored=False` raises `UntrustedArchiveError`; explicit `allow_unanchored=True` is allowed for diagnostic inspection and records `trust_status=TrustStatus.SELF_CONSISTENT_UNANCHORED`).
  - Runs `extract_archive_bundle(reader, resolved_bundle_id, private_extract_dir, anchor=anchor, require_registered=True)` into a private `0o700` temp directory (removed unconditionally in `finally:`) so all 18/19 artifacts (every Parquet file, control manifest, revision manifest, correction report, serving projections, and optional pinned score exceptions) are verified before PostgreSQL starts or stages a single row.
- **Staging & activation via real `season/release.py`:**
  - Reads `run-manifest.json`, `verification.json`, `serving-projections.json`, and `revision-manifest.json` from `private_extract_dir` via `read_regular_file_bytes_nofollow`, re-verifying SHA-256s against `extraction_result.verification_report`.
  - When `activate=True` (default):
    - Installs a candidate-scoped `season_release_policies` row as `cks_owner` with `decision_ref="disposable_pg_restore_rehearsal_only"` (explicitly marked `synthetic_disposable_policy_installed=True` in the receipt).
    - If `environment == "production"`: creates both `restore_preview` and `restore_production` inside the disposable cluster, stages + activates `preview-<run_id>` in `restore_preview` as `cks_preview_pipeline`, opens a server-enforced read-only connection (`options="-c default_transaction_read_only=on"`) as `cks_preview_pipeline` to `restore_preview`, and passes `preview_conn` into `release.activate_release()` on `restore_production` as `cks_prod_pipeline`.
    - Stages via `release.stage_release(..., run_manifest_uri=run_manifest["run_manifest_logical_uri"], environment=environment, projection_set=manifest.projection_set, expected_active_release_id=None)` and activates via `release.activate_release(...)` inside caller-owned `psycopg` transactions (`autocommit=False`).
  - When `activate=False` (`stage_only`): installs no policy row, runs `release.stage_release(...)`, commits, and asserts `status == "staged"`, zero active release pointer, and zero `season_release_history` rows.
- **Independent read-only serving-state equivalence (`verify_restored_serving_state`):**
  - Opens a fresh server-enforced read-only connection (`options="-c default_transaction_read_only=on"`) as **`cks_web_reader`**, verifying:
    1. `db_readback = release.verify_release_readback(ro_conn, release_id=expected_release_id, environment=environment, expected_projection_checks=verification_doc["projection_checks"], require_read_only=True)`.
    2. `db_readback["readback_sha256"] == archive_manifest.projection_checks_sha256` (and `== activation_receipt["readback_sha256"]` when `activate=True`, and `== binding.projection_checks_sha256` when bound).
    3. `db_readback["run_manifest_uri"] == f"season-run:{manifest.run_id}/run-manifest.json"` and `db_readback["verification_uri"] == f"season-run:{manifest.run_id}/verification.json"` (zero local filesystem URIs in PostgreSQL).
    4. `public.prediction_runs` rows selected via `WHERE run_id IN (SELECT run_id FROM season_release_site_week_selections WHERE release_id = %s)` match `serving-projections.json["prediction_runs"]` count (`active_week + 1`) and normalized row content under `release._normal()`.
    5. Every `season_release_<base>` table in `release.PROJECTION_KEYS` outside `PROJECTION_SETS[manifest.projection_set]` contains exact `0` rows for `release_id`.
    6. Active/by-ID web release-context SQL (mirroring `web/src/lib/season-release-context.ts`: `projection_keys`, `charts_v1..v3` relation checks, zero missing `CORE_RELEASE_TABLES`) resolves the exact `chart_set` declared in `contracts/projection_sets.json` and `epa_source(manifest.projection_set)`.
    7. Runtime security & immutability assertions (inside rolled-back savepoints): `cks_web_reader` blocked from `season_release_policies`/`season_release_history` and writes; `cks_pipeline` blocked from `UPDATE`/`DELETE` on `season_releases` and `season_release_*`; `cks_owner` `UPDATE`/`DELETE` on `season_release_*` and `DELETE` on `season_releases` blocked by immutability triggers.
- **Multi-release upgrade & rollback lifecycle (`verify_multi_release_lifecycle_in_disposable_pg`):**
  - Stages and activates an ordered sequence of archived bundles spanning multiple projection-set eras into one disposable database, then executes `release.rollback_release(..., owner_authorized=True, decision_ref="disposable_pg_rollback_rehearsal")` as `cks_owner` backward and forward, verifying `verify_restored_serving_state` as `cks_web_reader` at every transition.
- **Rehearsal harness & CLI (`run_r2_pg_restore_rehearsal`, `scripts/ops/rehearse_r2_pg_restore.py` — D4):**
  - Structurally hardcoded to `mode="rehearsal"` (`rehearsal/n1b/<slug>` read-only or `rehearsal/n1c/<slug>` read/write) and local `DisposablePgCluster` (never accepts `--database-url`, never accesses `archives/season-releases/v1` or Neon).
  - Supports **both** D4 Task 5 scenarios:
    - **Scenario A (`--verify-existing-n1b-prefix rehearsal/n1b/<slug>`):** Read-only on R2 (`CFB_R2_ARCHIVE_READ_*` only; zero R2 writes) — restores the live `N1b` Task 5 bundles (`resume_v2` 19-file + `preview` binding and `core_v1` 18-file) from Cloudflare R2 into local `DisposablePgCluster` and proves serving-state equivalence.
    - **Scenario B (`--confirm-rehearsal [--rehearsal-id <slug>]`):** Cold-start synthetic multi-era rehearsal under `rehearsal/n1c/<slug>` covering all 8 projection-set shapes (`core_v1`, `charts_v1`, pre-`0029` `charts_v2`, post-`0029` `charts_v2`, `charts_v3`, pre-`0029` `resume_v1`, post-`0029` `resume_v1`, `resume_v2` 19-file), Preview stage-only & activated restores, Production activated restore with disposable Preview proof, multi-era `core_v1` $\rightarrow$ pre-`0029` `resume_v1` $\rightarrow$ `resume_v2` upgrade + owner rollback round-trip, `audit_archive_orphans`, and mandatory completeness gating (`overall_passed`, `mandatory_checks_complete`, `missing_mandatory_checks`) in a secret-free JSON receipt.

#### 4. Downstream dependencies and gates for `N1d` and `N2`

- **`N1d` (Historical 2026 Release Inventory & Canonical Backfill) entry gates:**
  1. `N1c` Phase 1 (Tasks 1–4) + separately authorized Task 5 live synthetic R2-to-disposable-PG rehearsal passed with committed secret-scanned receipt.
  2. Deferred `N1b` short-lived `rehearsal-locked` 1-day Bucket Lock `409` experiment executed (or owner retention-lock policy recorded), and `cks-picks-cfb-archive` verified to have 7-day `AbortIncompleteMultipartUpload` enabled and **zero** object-expiration lifecycle rules intersecting `archives/season-releases/v1/`.
  3. Read-only inventory of Neon (`season_releases` + `season_release_history`) against local disk prepared directories and prior prune exports classifies every 2026 release honestly into:
     - **Tier 1:** Complete 18/19-file prepared candidate on disk matching Neon's `season_releases` digests and `readback_sha256` (eligible for `season_release_archive_v1` backfill).
     - **Tier 2:** Live in Neon without local prepared Parquet frames (never fabricate Parquet frames or claim `EXACT_PREPARED_PRESERVATION`; requires explicit owner decision on hash-verified reconstruction vs. distinct serving-only snapshot schema).
     - **Tier 3:** Previously pruned from Neon (`2026-11-15`, `2026-12-07`, `2026-12-13`), recorded honestly in the ledger.
  4. Every backfilled canonical release passes independent `R2ArchiveStoreReader` verification AND `N1c` disposable-PG restoration with `db_readback["projection_checks"] == neon.projection_checks` and `db_readback["readback_sha256"] == neon.readback_sha256`.
- **`N2` (Supported Neon Release Retention & Pruning) entry gates:**
  1. `N1d` historical backfill certified, `N1e` weekly automation archiving integrated on `dev`, and owner-approved Bucket Lock enabled on `archives/season-releases/v1/`.
  2. `prune_season_releases.py` enforces a mandatory **pre-delete live R2 + Neon anchor verification gate** (verifying `releases/<env>/<release_id>/binding.json`, registered `bundle_id`, and `TrustedArchiveAnchor` derived from the live Neon `season_releases` row before disabling any trigger or deleting any row).
  3. Active release and designated Production rollback target residency floor (`>= 2`–`3` hot releases) are protected unconditionally in Neon.

## Ordered changes

### Task 1: Surgical `season/release.py` historical-set compatibility, readback helper & strict operational regression tests
- **Files:**
  - `[MODIFY]` `src/cks_picks_cfb/season/release.py`
  - `[MODIFY]` `tests/test_season_release.py`
- **Intended change:** Implement the explicit-`projection_set` historical compatibility refinements (`_sha(revision_raw)` check + conditional `_bind_yardage_evidence`, chart-set-aware `_check_chart_scope`, and pre-`0029` `POST_STAGING_NULLABLE_COLUMNS` support exclusively when `projection_set is not None and projection_set != STAGING_PROJECTION_SET`) plus public read-only `verify_release_readback()`. Add explicit regression tests in `tests/test_season_release.py` verifying BOTH that operational staging (`projection_set=None` and `projection_set="resume_v2"`) remains strictly unchanged and refuses every non-`resume_v2` candidate and missing `0029` column, AND that explicit historical `projection_set` staging + `verify_release_readback()` work cleanly across `core_v1`, `charts_v1`, pre-`0029` `charts_v2`/`resume_v1`, and `resume_v2`.
- **Acceptance & focused validation:** `PYTHONPATH=src:. ../../.venv/bin/pytest -q tests/test_season_release.py` passes 100%.

### Task 2: `N1c` archive errors, rehearsal namespace widening, release-binding resolver & `DisposablePgCluster`
- **Files:**
  - `[MODIFY]` `src/cks_picks_cfb/season/archive/errors.py`
  - `[MODIFY]` `src/cks_picks_cfb/season/archive/r2_store.py`
  - `[MODIFY]` `src/cks_picks_cfb/season/archive/verifier.py`
  - `[NEW]` `src/cks_picks_cfb/season/archive/pg_disposable.py`
- **Intended change:** Add typed `ArchiveRestore*` / `PgBinaryNotFoundError` exceptions; widen `_REHEARSAL_PREFIX_RE` / `_LOCKED_REHEARSAL_PREFIX_RE` in `r2_store.py` from `n1b` to `n1[bc]`; add `resolve_release_binding()` in `verifier.py`; implement `find_postgres_binaries()` and `DisposablePgCluster` (private `0o700` dirs, `listen_addresses=''`, `unix_socket_permissions=0700`, sanitized `PG*` / `*DATABASE_URL*` env, server-side provenance assertions, live-equivalent roles, `apply_migrations()` template bootstrap, catalog/trigger/ACL auditor, and unconditional `stop()` + `atexit` teardown).
- **Acceptance & focused validation:** Existing `test_season_archive_local.py` and `test_season_archive_r2.py` pass with zero regressions, plus `DisposablePgCluster` boots, migrates `0000` + `0002..0030`, audits triggers/ACLs, ignores poisoned `DATABASE_URL`/`PGHOST`, and cleans up 100% on teardown.

### Task 3: End-to-end restoration engine, serving-state equivalence verifier, rehearsal harness & CLI
- **Files:**
  - `[NEW]` `src/cks_picks_cfb/season/archive/restore.py`
  - `[NEW]` `scripts/ops/rehearse_r2_pg_restore.py`
  - `[MODIFY]` `src/cks_picks_cfb/season/archive/__init__.py`
- **Intended change:** Implement `RestoredCapability`, `ServingEquivalenceSummary`, `ArchiveRestoreReport`, `restore_archive_bundle_to_disposable_pg()`, `verify_restored_serving_state()`, `verify_multi_release_lifecycle_in_disposable_pg()`, `run_r2_pg_restore_rehearsal()` (supporting both D4 Scenario A read-only `N1b` prefix verification and Scenario B multi-era `rehearsal/n1c/<slug>` publish+restore matrix with `MANDATORY_RESTORE_REHEARSAL_CHECKS` completeness gating), CLI `scripts/ops/rehearse_r2_pg_restore.py` (structurally incapable of targeting canonical archives or external databases), and `__init__.py` exports.
- **Acceptance & focused validation:** Full rehearsal and CLI execute cleanly offline against `FakeR2Client` + local `DisposablePgCluster` and emit a validated, secret-free, local-path-free JSON receipt.

### Task 4: Comprehensive offline + real disposable-PostgreSQL test & fault-injection suite
- **Files:**
  - `[NEW]` `tests/test_season_archive_restore_pg.py`
  - `[MODIFY]` `tests/test_season_archive_r2.py` (narrow unit check for `rehearsal/n1c/<slug>` acceptance and canonical rejection)
- **Intended change:** Implement the complete real-PostgreSQL + `FakeR2Client` test suite covering all 8 historical/current projection-set shapes, all 3 locator modes, Preview/Production stage-only & activated restores, multi-era upgrade + owner rollback round-trip, optional Node TypeScript `season-release-context.ts` / `release-readback.ts` verification when `web/node_modules` is present, strict operational staging refusal regression checks in real Postgres, ambient env poisoning, reader-only enforcement, unanchored/mismatched-anchor refusals, corrupt/truncated R2 stream & binding detection, missing-migration schema refusal, post-stage single-cell corruption detection, immutability trigger/privilege enforcement, crash teardown cleanup verification, and full offline CLI rehearsal verification.
- **Acceptance & focused validation:** Every test in `tests/test_season_archive_restore_pg.py`, `tests/test_season_release_postgres.py`, and all offline gates in Validation below pass with zero leftover processes or temporary directories.

### Task 5: Live synthetic R2-to-disposable-PostgreSQL rehearsal (SEPARATELY GATED — NOT AUTHORIZED IN PHASE 1)
- **Prerequisite gate:** Phase 1 (Tasks 1–4) implemented, reviewed, and passing all offline + local disposable-PostgreSQL gates; owner issues separate explicit authorization to execute live R2 calls.
- **Execution scope when authorized (D4 Scenarios A & B):**
  1. **Scenario A (Read-only R2 cross-session continuity):** Run `scripts/ops/rehearse_r2_pg_restore.py --verify-existing-n1b-prefix rehearsal/n1b/20261220173425z-9e08cc5d` using `CFB_R2_ARCHIVE_READ_*` ONLY (zero R2 writes) to restore the actual `N1b` Task 5 live bundles (`resume_v2` 19-file + `preview` binding, `core_v1` 18-file) from `cks-picks-cfb-archive` into a local `DisposablePgCluster`.
  2. **Scenario B (Full multi-era synthetic matrix):** Run `scripts/ops/rehearse_r2_pg_restore.py --confirm-rehearsal` under a fresh cold-start prefix `rehearsal/n1c/<slug>` to publish and independently restore all 8 historical/current shapes, Production activation with disposable Preview proof, and multi-era owner rollback round-trip into `DisposablePgCluster`.
  3. Persist sanitized, secret-scanned JSON receipt(s) under `session_logs/2026-12-20/n1c-03-live-restore-rehearsal-receipt.json` and log under `session_logs/2026-12-20/n1c-03-live-restore-rehearsal.md`.

## Validation

Required Phase 1 validation commands inside `.worktrees/n1a-local-release-archive` (on branch `infra/n1c-disposable-pg-restore`):

1. Pure archive & release unit suites (sandboxed):
   ```bash
   PYTHONPATH=src:. ../../.venv/bin/pytest -q \
     tests/test_season_archive_local.py \
     tests/test_season_archive_r2.py \
     tests/test_season_verification.py \
     tests/test_season_projection_common.py \
     tests/test_season_release.py
   ```
2. Real disposable socket-only PostgreSQL suites (offline; requires `shmget` outside macOS Seatbelt with empty DB/provider env vars):
   ```bash
   DATABASE_URL="" PREVIEW_DATABASE_URL="" TEST_DATABASE_URL="" CFBD_API_KEY="" \
   PYTHONPATH=src:. ../../.venv/bin/pytest -q \
     tests/test_season_archive_restore_pg.py \
     tests/test_season_release_postgres.py
   ```
3. Formatting & lint checks:
   ```bash
   ../../.venv/bin/ruff check \
     src/cks_picks_cfb/season/release.py \
     src/cks_picks_cfb/season/archive \
     scripts/ops/rehearse_r2_archive.py \
     scripts/ops/rehearse_r2_pg_restore.py \
     tests/season_archive_fixtures.py \
     tests/test_season_release.py \
     tests/test_season_archive_local.py \
     tests/test_season_archive_r2.py \
     tests/test_season_archive_restore_pg.py
   ../../.venv/bin/ruff format --check \
     src/cks_picks_cfb/season/release.py \
     src/cks_picks_cfb/season/archive \
     scripts/ops/rehearse_r2_archive.py \
     scripts/ops/rehearse_r2_pg_restore.py \
     tests/season_archive_fixtures.py \
     tests/test_season_release.py \
     tests/test_season_archive_local.py \
     tests/test_season_archive_r2.py \
     tests/test_season_archive_restore_pg.py
   ```
4. Contracts, quality registry, strict MkDocs, CLI help, and clean diff checks:
   ```bash
   PYTHONPATH=src:. ../../.venv/bin/python contracts/validation.py
   PYTHONPATH=src:. ../../.venv/bin/python -m cks_picks_cfb.quality --verify-registry
   ../../.venv/bin/mkdocs build --strict -d /tmp/n1c-mkdocs-check
   PYTHONPATH=src:. ../../.venv/bin/python scripts/ops/rehearse_r2_pg_restore.py --help
   git diff --check && git status --short
   ```

Mandatory test scenarios verified by `tests/test_season_release.py` and `tests/test_season_archive_restore_pg.py`:

- **Operational staging protection regressions:** `stage_release(..., projection_set=None)` and `projection_set="resume_v2"` reject `core_v1`, `charts_v1`, `charts_v2`, `charts_v3`, `resume_v1`, missing `chart_yardage_recomputed`, missing `off_success_ot_n`/`off_success_ot_sum`, and partial/forged payloads leaving zero database rows.
- **Full 8-shape historical/current restoration matrix:** `core_v1`, `charts_v1`, pre-`0029` `charts_v2`, post-`0029` `charts_v2`, `charts_v3`, pre-`0029` `resume_v1`, post-`0029` `resume_v1`, and `resume_v2` (18-file and 19-file with `score_reconciliation_exceptions`) restored from `FakeR2Client`-backed `R2ArchiveStoreReader` into `DisposablePgCluster`, passing `release.verify_release_readback()` (`readback_sha256 == archive_manifest.projection_checks_sha256`), `prediction_runs` parity, zero-row unpopulated table checks, and expected `chart_set` resolution.
- **Locator, environment & lifecycle coverage:** Resolution by `bundle_id`, `(season, run_id)`, and `(environment, release_id)` binding; Preview `stage_only` and `activate=True`; Production `stage_only` and `activate=True` (with real `_preview_proof` across two disposable DBs); multi-era upgrade (`core_v1` $\rightarrow$ pre-`0029` `resume_v1` $\rightarrow$ `resume_v2`) + `cks_owner` `rollback_release()` backward and forward round-trip.
- **Isolation, trust, corruption & cleanup:** Poisoned ambient `DATABASE_URL`/`PREVIEW_DATABASE_URL`/`TEST_DATABASE_URL`/`PGHOST`/`PGPORT` ignored; `ArchiveStoreWriter` handle rejected; unanchored restore refused by default (`allow_unanchored=False`); wrong anchor, tampered binding, uncommitted bundle, corrupt/truncated R2 stream, missing migration table, and post-stage single-cell DB tampering (`season_release_*` and `prediction_runs`) all fail closed; immutability triggers and `cks_pipeline`/`cks_web_reader` privilege boundaries hold; zero running `postgres` PIDs and zero leftover `cluster_root`/`socket_dir`/`extract_dir` paths remain after normal completion or injected mid-restore failure.
- **Offline rehearsal & CLI:** `run_r2_pg_restore_rehearsal()` and `scripts/ops/rehearse_r2_pg_restore.py` pass offline against `FakeR2Client` (both D4 Scenario A and Scenario B), verify `overall_passed=True` + `mandatory_checks_complete=True`, and emit a secret-free, local-path-free JSON receipt.

## Handoff/amendments

- **Approval state:** Approved by owner on 2026-12-20 (D1–D3 approved as recommended; both D4 Task 5 scenarios approved with live Task 5 separately gated; strict operational release validation + regression tests required).
- **Phase 1 completion (2026-12-20, branch `infra/n1c-disposable-pg-restore` off plan commit `c9e4a624`):**
  - Implemented Tasks 1–4 strictly offline + local air-gapped socket-only disposable PostgreSQL (`317 passed` across `test_season_archive_local.py`, `test_season_archive_r2.py`, `test_season_verification.py`, `test_season_projection_common.py`, and `test_season_release.py`; `160 passed, 18 skipped` across `test_season_archive_restore_pg.py` (`22/22` passed, `0` skipped) and `test_season_release_postgres.py` (`138` passed, `18` `web/node_modules`-gated skips); Ruff check & format, `contracts/validation.py`, `quality --verify-registry`, `mkdocs build --strict`, `rehearse_r2_pg_restore.py --help`, and `git diff --check` all passed cleanly).
  - **Mechanical implementation notes (zero material amendments):**
    - Added optional `post_stage_hook` parameter to `restore_archive_bundle_to_disposable_pg()` so offline fault-injection tests deterministically exercise post-stage single-cell DB corruption detection (`season_release_games` and `public.prediction_runs`) and mid-restore crash teardown without modifying database production code.
    - Verified `tables_complete` in `verification.py` already catches mixed `0029` column presence before `stage_release()`'s column-set guard, so Task 1 regression tests verify both mixed-row rejection (`tables_complete`) and uniform single-column `off_success_ot_n` omission rejection (`projection columns differ: team_game_stats`).
  - **Final review remediation & full-suite closure (2026-12-20, post-`1170a688`):**
    - Installed worktree web dependencies (`npm ci --prefix web`, gitignored) to resolve all 18 `web/node_modules`-gated skips in `tests/test_season_release_postgres.py`.
    - Scoped `POST_STAGING_NULLABLE_COLUMNS` strictly to pre-`0030` sets (`charts_v1`, `charts_v2`, `resume_v1`) so explicit `charts_v3` and `resume_v2` staging/readback refuse omitted `0029` columns; fixed omitted-key `Jsonb` NULL insertion and partial chart-table guards in `season/release.py`.
    - Hardened TOCTOU and trust boundaries: pinned `extract_archive_bundle()`'s re-read manifest SHA-256 against `report.archive_manifest_sha256`, removed the unhashed double-GET in `_build_n1b_cross_session_anchor()` and verified all 11 deterministic manifest invariants, strengthened `resolve_run_bundle()` and `resolve_release_binding()` cross-checks (including optional anchor fields), and enforced `rehearsal/n1b/` vs `rehearsal/n1c/` prefix separation + empty `--rehearsal-id` rejection.
    - Hardened `DisposablePgCluster` isolation & cleanup: minimal allowlist `_sanitized_pg_env()`, thread-safe `_PG_ENV_LOCK` `_stripped_pg_env()`, `weakref.finalize` + chained `SIGTERM` cleanup, `postmaster.pid` line-2 `data_dir` validation before `SIGKILL`, `pg_ctl stop` timeout (`35s`), accurate re-entrant `stop()`, and fail-closed cleanup + clean `orphan_report` + `cluster_teardown_verified` gates.
    - Hardened serving-state verification: separate writable `cks_web_reader` ACL probe catching only `InsufficientPrivilege`, `activated_at` verification in `_check_web_release_context_sql()`, full `season_releases` identity/digest and `season_release_history` readback assertions, owner `DELETE` trigger probe, and typed PostgreSQL schema error classification.
    - Re-validated cleanly: **`318 passed`** (pure archive/season unit suites) and **`180 passed, 0 skipped`** (`24/24` in `tests/test_season_archive_restore_pg.py` + `156/156` in `tests/test_season_release_postgres.py`, including all 18 web-dependent tests), plus Ruff, contracts, quality registry, strict MkDocs, CLI `--help`, `git diff --check`, and zero leftover temp directories.
  - **Task 5 live synthetic R2-to-disposable-PostgreSQL rehearsal completion (2026-12-20, executed on `59a33e8d`):**
    - **Scenario A (read-only archive credentials only, zero writes):** Restored both existing `N1b` live bundles under `rehearsal/n1b/20261220173425z-9e08cc5d` (`bundle-2026-586eb51deb5f4553d05d3d0a5d072d95` 19-file `resume_v2` via Preview binding + `bundle-2026-fddc78ee90349032e0c908eee811c332` 18-file `core_v1` via `(season, run_id)`) in `19.05s` (`3/3` mandatory checks passed, `overall_passed=true`, `writer_metrics=null`, `GetObject=110`, `HeadObject=9`, `ListObjectsV2=1`, `retries={}`, peak reader temp `77,027` bytes). Receipt: `session_logs/2026-12-20/n1c-03-live-rehearsal-scenario-a-receipt.json`.
    - **Scenario B (fresh `rehearsal/n1c/20261220230852z-2c79081c` prefix, separate reader/writer credentials):** Published and restored all 8 historical & current projection shapes (`core_v1`, `charts_v1`, pre/post-`0029` `charts_v2`, `charts_v3`, pre/post-`0029` `resume_v1`, 19-file `resume_v2` Preview stage-only, Preview activated binding, Production activated with real disposable Preview read-only proof), plus multi-era `core_v1 -> pre-0029 resume_v1 -> resume_v2` upgrade and `cks_owner` rollback round-trip (`6` transitions) and `audit_archive_orphans` in `184.56s` (`14/14` mandatory checks passed, `overall_passed=true`, `0` orphaned blobs, `0` uncommitted manifests/runs, `0` unparseable keys, `42` stored blobs totaling `94,263` bytes from `920,046` raw bytes with `103` cross-bundle blob reuses, `retries={}`). Receipt: `session_logs/2026-12-20/n1c-03-live-rehearsal-scenario-b-receipt.json`.
    - Both receipts passed automated secret scanning against `.env` credentials/paths/URLs; zero leftover `/tmp/cks-pg-*`, `/tmp/cfb-disposable-pg-*`, or `/tmp/cfb-archive-restore-*` directories remained; zero live Neon access, historical backfill, Bucket Lock changes, pruning, merges, or pushes occurred.
    - Full evidence and `N1d` readiness assessment recorded in `session_logs/2026-12-20/n1c-03-live-restore-rehearsal.md`.
- **Isolation rule:** Execute Phase 1 (Tasks 1–4, strictly offline + local disposable socket-only PostgreSQL) in a fresh Terra implementation session exclusively inside `/Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.worktrees/n1a-local-release-archive` on stacked branch `infra/n1c-disposable-pg-restore`. Do not touch the root worktree (`dev`), Claude's V6 research worktrees, `infra/n1a-local-release-archive`, `infra/n1b-r2-release-archive`, shared indexes/status/Makefile/pyproject.toml/CI/contracts, live Cloudflare R2, Neon, or real 2026 datasets. Stop before Task 5 live R2 execution. Commit locally on `infra/n1c-disposable-pg-restore`; do not merge or push.
- **Amendment rule:** Mechanical implementation adjustments that preserve every interface, invariant, operational safety gate, scope boundary, and acceptance criterion above must be recorded under this heading. Any material conflict or apparent need to modify an out-of-scope repository file requires an immediate stop and escalation back to planning.

### Consolidated Terra Execution Prompt (Offline Phase 1 — Tasks 1–4)

```text
Use the repository-local implement-plan skill and implement Phase 1 (Tasks 1–4, strictly offline + local disposable socket-only PostgreSQL) of the approved contract inside the isolated worktree `/Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.worktrees/n1a-local-release-archive` on branch `infra/n1c-disposable-pg-restore` at:

docs/plans/2026-12-20/n1c-disposable-pg-restore.md

Treat it as authoritative. Preserve every N1a/N1b invariant, strict operational release validation (`stage_release(..., projection_set=None)` and `projection_set="resume_v2"` unchanged and backed by regression tests), air-gapped socket-only `DisposablePgCluster` isolation (`listen_addresses=''`, `unix_socket_permissions=0700`, stripped `PG*`/`*DATABASE_URL*`, server-side provenance assertions, guaranteed teardown), canonical `season/release.py` readback equivalence across all 8 historical/current projection-set shapes (`core_v1`..`resume_v2`, pre/post-0029), both D4 rehearsal modes in `scripts/ops/rehearse_r2_pg_restore.py`, and secret-free JSON receipts.

Work exclusively inside `.worktrees/n1a-local-release-archive` on `infra/n1c-disposable-pg-restore`; do not touch the root worktree (`dev`), Claude's V6 research worktrees, `infra/n1a-local-release-archive`, `infra/n1b-r2-release-archive`, shared indexes/status/Makefile/pyproject.toml/CI/contracts, live Cloudflare R2, Neon, or real 2026 datasets. Do NOT run Task 5 (live synthetic R2 rehearsal requires separate explicit owner authorization). Run all required Phase 1 validation commands (running the local disposable-PostgreSQL pytest commands with empty DB/provider env vars outside macOS Seatbelt if `initdb` hits `shmget` restriction), record `session_logs/2026-12-20/n1c-02-implement-disposable-pg-restore.md`, update the contract's Phase 1 completion notes, commit locally on `infra/n1c-disposable-pg-restore`, and do not merge or push. This request explicitly authorizes offline Phase 1 (Tasks 1–4) implementation.
```
