# Session: Plan N1d (Historical 2026 Release Inventory and Canonical Archive Backfill)

## TL;DR

- **Worked On:** Read-only planning and contract design for `N1d` (historical 2026 release inventory, classification, storage/cost estimation, deferred Bucket Lock rehearsal & permanent retention configuration, idempotent canonical R2 backfill with independent verification and disposable PostgreSQL/Neon equivalence, and downstream `N1e`/`N2` readiness gates), resuming from `.worktrees/n1a-local-release-archive` on `infra/n1c-disposable-pg-restore` (`1187ee68`).
- **Outcome:** Owner approved decisions **D1–D4** on 2026-12-20. Created stacked branch `infra/n1d-historical-backfill` off `1187ee68` and persisted the approved Sol-to-Terra implementation contract and this planning session log as a separate plan commit (zero implementation code edited, zero live Neon/R2 operations, zero merges/pushes).
- **Plan Contract:** [`docs/plans/2026-12-20/n1d-historical-backfill.md`](../../docs/plans/2026-12-20/n1d-historical-backfill.md)
- **Approval / Status:** `Approved` — Phase 1 (Tasks 1–3: offline tooling + read-only 2026 live inventory) authorized; Phase 2 (Bucket Lock rehearsal & permanent retention) and Phase 3 (canonical backfill writes) separately gated.
- **Blockers:** `None`
- **Next:** Fresh Terra session executes Phase 1 ONLY (Tasks 1–3) on `infra/n1d-historical-backfill` and stops after committing the secret-scanned 2026 inventory report for owner review.

**tags:** ["planning", "infrastructure", "archive", "r2", "postgres", "n1d"]

## Context and Decisions

- Resumed from `.worktrees/n1a-local-release-archive` at `1187ee68` (`infra/n1c-disposable-pg-restore` complete with live Scenario A `3/3` and Scenario B `14/14` passing) and stacked `infra/n1d-historical-backfill` directly off `1187ee68` so `infra/n1a-local-release-archive` (`9acaa719`), `infra/n1b-r2-release-archive` (`e8766b88`), `infra/n1c-disposable-pg-restore` (`1187ee68`), root `dev`, and Claude's V6 research remain untouched.
- Audited committed repository evidence without live Neon or R2 calls: `docs/status.md`, `contracts/migrations/0025_season_releases.sql`, `.github/workflows/weekly-season-update.yml`, `scripts/ops/weekly_automation.py`, `scripts/ops/rehearse_r2_archive.py`, `scripts/ops/with_{preview,production_pipeline,production_owner}_env.sh`, `conf/season/2026/` (`git log` of `score_reconciliation_exceptions.json`), and prior prune logs/exports (`2026-11-15`, `2026-12-07`, `2026-12-13`).
- Owner approved **D1–D4** as recommended:
  - **D1:** Strict 3-phase independently authorized rollout (Phase 1 offline tooling + read-only inventory; Phase 2 lifecycle + 1-day Bucket Lock `409` rehearsal + permanent Indefinite Bucket Lock; Phase 3 canonical backfill writes).
  - **D2:** Strict no-fabrication policy (`NEON_ONLY_MISSING_PREPARED` and `PRUNED_*` never fabricated into `N1a` bundles; live Neon-only releases flagged `NEON_PRUNE_BLOCKED`).
  - **D3:** Exclude unreleased local prepares by default; allow SHA-256-verified historical `score_reconciliation_exceptions.json` resolution from git history (`git show <code_sha>:<uri>`), failing closed on mismatch.
  - **D4:** Permanent Indefinite Bucket Lock scoped strictly to `archives/season-releases/v1/` alongside 7-day `AbortIncompleteMultipartUpload`; Phase 1B read-only Neon inventory via restricted `cks_preview_pipeline`/`cks_prod_pipeline` Keychain wrappers with server-enforced `default_transaction_read_only=on`.

## Files Modified

- `docs/plans/2026-12-20/n1d-historical-backfill.md` — Approved `N1d` Sol-to-Terra implementation contract.
- `session_logs/2026-12-20/n1d-01-plan-historical-backfill.md` — This planning session log.

## Validation

- [x] `../../.venv/bin/mkdocs build --strict -d /tmp/n1d-mkdocs-check && rm -rf /tmp/n1d-mkdocs-check`
- [x] `git diff --check` and `git status --short` (documentation-only plan commit on `infra/n1d-historical-backfill`)

## Handoff Notes

- **Resume at:** Fresh Terra implementation session running Phase 1 ONLY (Tasks 1–3) using the consolidated Terra prompt at the bottom of [`docs/plans/2026-12-20/n1d-historical-backfill.md`](../../docs/plans/2026-12-20/n1d-historical-backfill.md).
- **Watch out for:** Do NOT execute Phase 2 (Bucket Lock / retention) or Phase 3 (canonical R2 writes) during Phase 1; enforce server-side read-only Neon sessions (`default_transaction_read_only=on`, `_server_read_only(cur)`) and read-only R2 archive credentials (`CFB_R2_ARCHIVE_READ_*`).
