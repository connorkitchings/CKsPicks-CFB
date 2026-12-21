# Session: Plan N1c Isolated Disposable PostgreSQL Restoration and Serving-State Equivalence

## TL;DR

- **Worked On:** Architecture baseline reestablishment on `infra/n1b-r2-release-archive` (`e8766b88`), review of `N1a`/`N1b` archive modules, `season/release.py`, `db/migrations.py`, migrations `0025`–`0030`, `tests/pg_harness.py`, `tests/test_season_release_postgres.py`, and web release-readback contracts, followed by persisting the owner-approved Sol-to-Terra implementation contract for `N1c`.
- **Outcome:** Created stacked branch `infra/n1c-disposable-pg-restore` off `e8766b88` inside `.worktrees/n1a-local-release-archive` and persisted the approved `N1c` contract at [`docs/plans/2026-12-20/n1c-disposable-pg-restore.md`](../../docs/plans/2026-12-20/n1c-disposable-pg-restore.md) (preserving `infra/n1a-local-release-archive` at `9acaa719`, `infra/n1b-r2-release-archive` at `e8766b88`, and leaving `dev` / Claude's V6 research untouched).
- **Plan Contract:** [`docs/plans/2026-12-20/n1c-disposable-pg-restore.md`](../../docs/plans/2026-12-20/n1c-disposable-pg-restore.md)
- **Approval / Status:** `Approved` (owner approved D1–D3 as recommended and both D4 rehearsal scenarios with live Task 5 separately gated, plus strict operational release validation regression tests, on 2026-12-20).
- **Blockers:** `None` (Task 5 live synthetic R2-to-disposable-PostgreSQL rehearsal intentionally gated on separate explicit owner authorization after Phase 1 offline Tasks 1–4 pass).
- **Next:** Execute Phase 1 (Tasks 1–4, strictly offline + local disposable socket-only PostgreSQL) in a fresh Terra implementation session on `infra/n1c-disposable-pg-restore`.

**tags:** ["planning", "infrastructure", "archive", "postgres", "n1c"]

## Context and Decisions

- Verified `.worktrees/n1a-local-release-archive` clean on `infra/n1b-r2-release-archive` at `e8766b88`, confirmed all 49 `N1a`/`N1b` archive tests pass, verified PostgreSQL `14.25` binaries at `/opt/homebrew/bin`, and confirmed zero modifications on `dev` (`af36672f`) to `contracts/schema.sql`, `contracts/migrations/*`, `contracts/projection_sets.json`, `season/release.py`, or `db/migrations.py` since `f885c677`.
- Audited `N1b` for blockers: zero blocking defects found. Confirmed `ArchiveManifest.projection_checks_sha256` already matches `season/release.py:_activate()`'s `readback_sha256` bit-for-bit, and noted `_REHEARSAL_PREFIX_RE` in `r2_store.py` needs widening from `n1b` to `n1[bc]` for `N1c` rehearsal namespaces.
- Recorded macOS Seatbelt `shmget` behavior for PostgreSQL 14 `initdb` (`Operation not permitted` inside default agent CLI sandbox even with `listen_addresses=''`), specifying unsandboxed local execution with empty `DATABASE_URL`/`PREVIEW_DATABASE_URL`/`TEST_DATABASE_URL`/`CFBD_API_KEY` for disposable-PostgreSQL test suites only.
- Locked all four owner decisions into the persisted contract:
  - **D1:** Surgical backward-compatible extension to `src/cks_picks_cfb/season/release.py` (explicit historical `projection_set` support for `core_v1`, `charts_v1`, and pre-`0029` `POST_STAGING_NULLABLE_COLUMNS`, plus public read-only `verify_release_readback()`) while keeping operational `projection_set=None` and `projection_set="resume_v2"` strictly unchanged and guarded by regression tests.
  - **D2:** Stacked branch `infra/n1c-disposable-pg-restore` off `e8766b88` inside `.worktrees/n1a-local-release-archive`.
  - **D3:** Two-phase boundary — offline Tasks 1–4 first (using `FakeR2Client` + local socket-only `DisposablePgCluster`); live synthetic R2 Task 5 separately gated.
  - **D4:** Support both Task 5 live rehearsal scenarios in `scripts/ops/rehearse_r2_pg_restore.py` (Scenario A read-only cross-session restoration of `rehearsal/n1b/20261220173425z-9e08cc5d`; Scenario B full 8-shape multi-era matrix + Production activation + multi-era owner rollback under `rehearsal/n1c/<slug>`).

## Work Completed

- Created stacked branch `infra/n1c-disposable-pg-restore` off `e8766b88` inside `.worktrees/n1a-local-release-archive`.
- Persisted approved `N1c` implementation contract at [`docs/plans/2026-12-20/n1c-disposable-pg-restore.md`](../../docs/plans/2026-12-20/n1c-disposable-pg-restore.md) including existing architecture analysis, air-gapped `DisposablePgCluster` design, schema/migration compatibility across all 8 2026 shapes, `season/release.py` readback equivalence, failure/corruption/cleanup matrix, Phase 1 + Task 5 validation, `N1d`/`N2` entry gates, and consolidated Terra handoff prompt.
- Authored this `N1c`-prefixed planning session log.

## Files Modified

- `docs/plans/2026-12-20/n1c-disposable-pg-restore.md` — Approved `N1c` implementation contract.
- `session_logs/2026-12-20/n1c-01-plan-disposable-pg-restore.md` — Planning session log.

## Validation

- [x] `PYTHONPATH=src:. ../../.venv/bin/pytest -q tests/test_season_archive_local.py tests/test_season_archive_r2.py` (`49 passed` baseline confirmation)
- [x] `git diff --check` (in `.worktrees/n1a-local-release-archive`)
- [x] `../../.venv/bin/mkdocs build --strict -d /tmp/n1c-plan-mkdocs-check` (in `.worktrees/n1a-local-release-archive`)
- [x] `PYTHONPATH=src:. ../../.venv/bin/python contracts/validation.py` (in `.worktrees/n1a-local-release-archive`)

## Amendments and Blockers

- `None`

## Handoff Notes

- **Resume at:** Fresh Terra implementation session executing Phase 1 (Tasks 1–4, strictly offline + local disposable socket-only PostgreSQL) of [`docs/plans/2026-12-20/n1c-disposable-pg-restore.md`](../../docs/plans/2026-12-20/n1c-disposable-pg-restore.md) inside `.worktrees/n1a-local-release-archive` on branch `infra/n1c-disposable-pg-restore`.
- **Watch out for:** Do not run Task 5 (live synthetic R2 rehearsal) without separate explicit owner authorization; do not touch `dev`, Claude's V6 research worktrees, `infra/n1a-local-release-archive`, `infra/n1b-r2-release-archive`, shared indexes/status/Makefile/pyproject.toml/CI/contracts, live R2, Neon, or real 2026 datasets; commit locally only (no merge, no push).
