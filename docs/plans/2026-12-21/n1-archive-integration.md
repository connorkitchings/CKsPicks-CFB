# Step 1.1 integration contract: N1a to N1d archive tooling into local `dev` (2026-12-21)

> **Status (2026-12-21):** Implemented. Merge commit `5f76457f` is on local `dev` (not pushed). Approval source: owner chat 2026-12-21, including Amendment A1. See "Result".

Step 1.1 of the [project roadmap](../../planning/project-roadmap.md) merges the N1a to N1d season release archive tooling into `dev`, with its tests green. It is the prerequisite for Step 1.2, the N1d Phase 3 live backfill. Today the tooling exists only on local branch `infra/n1d-historical-backfill` (`5d7d29d3`, never pushed). This contract integrates the existing work unchanged. It does not redesign anything and does not push.

## Findings from the read-only inspection

- Merge base `f885c677`; local `dev` (`2b61c52b`) is 101 commits past it; the infra branch adds 26 commits. A dry run (`git merge-tree --write-tree`) was clean: no file changed on both sides.
- The infra branch changes 53 files. New: `src/cks_picks_cfb/season/archive/` (13 modules), four CLIs in `scripts/ops/`, five archive test modules plus `tests/season_archive_fixtures.py`, four contracts, session logs and receipts. Modified: `src/cks_picks_cfb/season/release.py`, `tests/test_season_release.py`, `.github/workflows/ci.yml`.
- Untouched: `pyproject.toml`, `uv.lock`, `Makefile`, `contracts/`, migrations, `conf/season/`, `web/`, `run_season.py`, `weekly_automation.py`, `weekly-season-update.yml`.

## Risks and handling

1. **`release.py` is the only change on the live weekly path.** Every current set requires `chart_yardage_recomputed`, so new weekly candidates get the same binding as before; relaxations apply only to `core_v1` and pre-0029 historical sets; the nullable overtime allowance narrows to `charts_v1`, `charts_v2`, `resume_v1`, and active Production `85c47f75` (`resume_v2`) and rollback targets (`resume_v1`) behave as before. No edits; compatibility is proved by `tests/test_season_release.py` and `tests/test_season_release_postgres.py`.
2. **Isolation.** Only the four `scripts/ops` archive CLIs import `season.archive`. `restore.py` and `rehearsal.py` lazily import `tests.*` on synthetic-rehearsal paths (run with `PYTHONPATH=src:.`). Known limitation, unchanged.
3. **PostgreSQL suites.** Evidence ran on local PostgreSQL 14; CI pins 16 and confirms only after an owner-authorized push. Suites skip silently without binaries, so zero skips are proven from JUnit. Local clusters need System V shared memory, so they run outside the agent sandbox. Both `-n 4` and serial modes are run.
4. **Parallel work.** No file overlap with V6 or CFP work. The N1d contract's "do not merge into `dev` while concurrent V6 research is active" line is superseded by the owner's 2026-12-21 roadmap direction, via a dated note.
5. **CI.** `ci.yml` is taken verbatim from the infra branch; it cannot be exercised without a push.
6. **Docs.** The roadmap and `docs/plans/index.md` describe the tooling as off `dev`; both are updated. `.agent/CONTEXT.md` still says "latest migration 0029" (predates this work; out of scope).

## Procedure

1. Record `dev`=`2b61c52b` and `infra/n1d-historical-backfill`=`5d7d29d3`; confirm the infra worktree is clean; leave the untracked repo-root file `0` alone.
2. Create branch `connor/n1-archive-integration` from `dev` in `.worktrees/connor-n1-archive-integration`; run `make web-install`.
3. Pre-merge baseline: `PYTHONPATH=src:. uv run pytest tests -q -n 4 -rs`; save the skip list.
4. Commit this contract and the planning log.
5. `git merge --no-ff infra/n1d-historical-backfill`. A merge commit keeps the 26 infra SHAs that the N1a to N1d contracts and receipts cite. Any conflict means stop.
6. Run the acceptance gates. Fix nothing in the infra code; a failure means stop and report.
7. One docs commit; re-run `mkdocs build --strict` and `git diff --check`.
8. Write the implementation log on the integration branch; then fast-forward local `dev` if it is still `2b61c52b`. If `dev` moved, inspect the new commits for overlap, merge `dev` into the integration branch, re-run the gates, then fast-forward.
9. Clean up with non-forced `git worktree remove` and `git branch -d` only. Keep `infra/n1a` to `infra/n1d` and `.worktrees/n1a-local-release-archive` untouched.

## Acceptance criteria

1. Full `make check` passes on the merged tree, run outside the sandbox.
2. `PYTHONPATH=src:. uv run pytest -q -W error tests/test_season_archive_local.py tests/test_season_archive_r2.py tests/test_season_archive_inventory.py tests/test_season_release.py -rs`: 0 failed, 0 skipped.
3. PostgreSQL suites, serial, mirroring the CI `database` job, with `DATABASE_URL`, `PREVIEW_DATABASE_URL`, `TEST_DATABASE_URL` and `CFBD_API_KEY` blanked, JUnit output, and the CI zero-skips script run verbatim. At least 156, 24 and 2 executed tests in `test_season_release_postgres`, `test_season_archive_restore_pg` and `test_season_archive_backfill`, each with 0 skipped; `find_postgres_binaries()` and `find_pg_bin()` resolve the same directory; the only skips are the baseline `TEST_DATABASE_URL`-gated suites.
4. Post-merge skip set equals the baseline skip set.
5. `mkdocs build --strict` and `git diff --check` pass; `git diff 5d7d29d3 HEAD -- .github/workflows/ci.yml` is empty; the roadmap, plans index and N1d contract no longer say the tooling is off `dev`; `ruff format --check` covers the new files.
6. Weekly operations unchanged: the changed-path list matches the infra change set plus this contract, its logs, the docs edits and the two Amendment A1 files (`scripts/research/export_2026_holdout.py`, `tests/test_export_2026_holdout.py`); `git diff 2b61c52b <final> -- scripts/pipeline scripts/ops/weekly_automation.py .github/workflows/weekly-season-update.yml Makefile conf contracts web` is empty; `rg "season\.archive" src scripts --glob '!src/cks_picks_cfb/season/archive/**'` matches only the four archive CLIs; no variable, secret, R2 object, Neon database or workflow is read or modified.
7. Preservation: the infra branch still equals `5d7d29d3` with a clean worktree; `dev`'s first-parent chain contains `2b61c52b`; nothing is pushed.

## Amendment A1 (owner, 2026-12-21)

**Failure.** The first full `make check` on the merged tree failed 3 tests in `tests/test_export_2026_holdout.py`. The holdout export's `verification_only_input` ruling (`scripts/research/export_2026_holdout.py`, `EXCEPTIONS_READERS` and `check_ruling`) scans `src/` and `scripts/` for `score_reconciliation_exceptions` and `.score_exceptions`, and withdraws the ruling when a reader is missing from `EXCEPTIONS_READERS`. Five merged archive modules mention the token, so the reader-set test failed; the ruling then rejected, which flipped `score_reconciliation_exceptions` and `revision_manifest` to `unverified` and failed the other two tests.

**Decision.** Option 1: classify the five modules as non-forecast readers. This is a compatibility correction that follows the precedent of `eb9a7701` and `d61114ae`, each of which added one reader to the same dict. `scan_repository`, `EXCEPTIONS_TOKENS`, `FORECAST_CLASSES` and `check_ruling` are unchanged, and the archive directory is not excluded from scanning. Every class is outside `FORECAST_CLASSES`.

| Module (`src/cks_picks_cfb/season/archive/`) | Class | Role |
|---|---|---|
| `builder.py` | `pin_copy` | Copies the pinned exceptions bytes, as declared by `revision-manifest.json`, into the archive bundle as a raw artifact. |
| `contracts.py` | `archive_schema` | Names `score_reconciliation_exceptions` as a required scientific key for sets that support pinned exceptions. It never reads the file. |
| `inventory.py` | `pin_integrity` | Resolves the pinned bytes by exact SHA-256 (embedded, working tree or git history) and fails closed on mismatch. |
| `rehearsal.py` | `synthetic_rehearsal` | Docstring mention only. Synthetic R2 rehearsal of 18- and 19-file prepared candidates. |
| `verifier.py` | `pin_integrity` | Strictly parses the pinned array and checks its SHA-256 and logical URI against the revision pin. |

**Concurrence.** Codex reviewed the five modules independently and agrees none feeds a forecast.

**Hash-dependency check.** The only pinned artifact tied to this exporter is `docs/plans/2026-12-20/evidence/holdout-week-evidence-2026-12-20.json` (`evidence_sha256: 2d0ec58a…`, pinned in `conf/research/offseason_2027/protocol.yaml`). Its hash still matches, and neither it nor the pin is touched. Its recorded readers map (11 readers) already predates the two Phase F readers added on 2026-12-21, so it is a frozen snapshot by design. No hash of the script's bytes appears in the repo, and no test or tool compares the live readers map to the frozen one.

**Changes.** `scripts/research/export_2026_holdout.py` gains the five entries. `tests/test_export_2026_holdout.py` gains `test_an_unclassified_reader_inside_the_archive_package_withdraws_the_ruling`, which shows fail-closed detection still covers the archive package.

## Owner refinements (binding)

1. Preserve the infra implementation, history, branches and worktree exactly.
2. Rollback is non-destructive only; cleanup uses non-forced commands, and a refusal is reported, not forced.
3. Validate only against isolated disposable local PostgreSQL clusters. No external database connection, live credential or cloud storage operation; database and R2 variables are blanked for every test run.
4. All gates are mandatory, including JUnit proof of zero skips.
5. Every report keeps two claims separate: validated locally on PostgreSQL 14, and PostgreSQL 16 CI validation pending an authorized push.
6. Implementation log, roadmap and docs updates are written on the integration branch, with `mkdocs --strict` and `git diff --check` re-run, before fast-forwarding `dev`.
7. If `dev` moves, inspect, merge into the integration branch, re-run the gates, then fast-forward; first-parent history is preserved.
8. The roadmap marks Step 1.1 complete and names Step 1.2 (owner authorization of the pilot canonical backfill) as the next action.

## Rollback (non-destructive only)

- Before the fast-forward: leave `dev` alone, keep the branch and worktree, report the failure.
- After: `git revert -m 1 <merge-sha>` plus reverts of the contract and docs commits, as new local commits on `dev`.
- Never `git reset --hard`, `git worktree remove --force` or `git branch -D` without separate owner authorization.

## Out of scope

Step 1.2 (the historical backfill), any R2, Neon or database access, Production operations, V6 or research changes, deployment, pushes, CI runs, changes to archive code, `release.py` or `ci.yml`, plans for Steps 1.2 to 1.8, and installing PostgreSQL 16 locally.

## Residual risks

- PostgreSQL 16 behavior of the restore suites is confirmed only by CI after an owner-authorized push.
- `src/` lazily imports `tests.` on the synthetic-rehearsal paths (known limitation, unchanged).
- Step 1.2 still needs explicit owner authorization for canonical R2 writes (`--confirm-canonical-backfill`, pilot `season-2026-85c47f754f2351405181a679`).

## Result

Merged into local `dev` as `5f76457f`, plus Amendment A1 (`0c1fd257`) and the docs commit. All acceptance gates passed locally on PostgreSQL 14: `make check` exit 0; 146 passed in the local archive and release suites; 156, 24 and 2 executed with 0 skipped in the three PostgreSQL suites; the post-merge skip count is 21, equal to the baseline. PostgreSQL 16 validation by CI is pending an owner-authorized push. Details: [session log 09](../../../session_logs/2026-12-21/09-n1-archive-integration.md).
