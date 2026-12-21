# 2026-12-21 Session 09: Step 1.1 archive tooling integration

Implements the approved [integration contract](../../docs/plans/2026-12-21/n1-archive-integration.md) on branch `connor/n1-archive-integration`.

## What was done

1. Committed the contract (`de0d36dd`) and merged `infra/n1d-historical-backfill` (`5d7d29d3`) into the branch as `5f76457f`. The infra branch and its worktree were not touched.
2. First full `make check` on the merged tree failed 3 tests in `tests/test_export_2026_holdout.py`. The holdout export's `verification_only_input` ruling scans `src/` and `scripts/` for `score_reconciliation_exceptions` and `.score_exceptions` and withdraws itself when a reader is missing from `EXCEPTIONS_READERS`. Five archive modules mention the token, so the reader-set test failed, the ruling rejected, and the exceptions and revision-manifest rows flipped to `unverified`.
3. Owner authorized Option 1 (Amendment A1): classify the five modules as non-forecast readers. Codex reviewed them independently and agreed. The hash-dependency check found no pin on the exporter's bytes; the frozen evidence file (`2d0ec58a…`) and its protocol pin are untouched. Amendment commit `0c1fd257`: five entries in `EXCEPTIONS_READERS` and the test `test_an_unclassified_reader_inside_the_archive_package_withdraws_the_ruling`. A second `make check` run caught one `ruff format` difference in the new test; it was folded into the same commit.
4. Docs commit: roadmap (Step 1.1 done, Step 1.2 owner authorization next), plans index, the N1d contract's dated commit-policy note, contract status.

## Gate evidence (local, PostgreSQL 14; PostgreSQL 16 CI pending an authorized push)

- `tests/test_export_2026_holdout.py`: 32 passed.
- `make check`: exit 0.
- Archive and release suites with `-W error`, database and R2 variables blanked: 146 passed, 0 skipped.
- PostgreSQL suites run serially with the CI file list and JUnit output, variables blanked: 193 passed, 8 skipped (all `TEST_DATABASE_URL`-gated). The CI zero-skip script logic gave `test_season_release_postgres` 156, `test_season_archive_restore_pg` 24 and `test_season_archive_backfill` 2 executed, 0 skipped. `find_pg_bin()` and `find_postgres_binaries()` both resolve `/opt/homebrew/bin`.
- Full `tests -n 4`: 5265 passed, 21 skipped, equal to the baseline skip count; every skip is an environment-gated suite and none is an archive test.
- Evidence file SHA-256 still `2d0ec58a…`; `git diff 2b61c52b -- conf/research docs/plans/2026-12-20/evidence` is empty.
- `git diff 5d7d29d3 HEAD -- .github/workflows/ci.yml` is empty; the weekly-path diff against `2b61c52b` is empty.
- `rg "season\.archive"` outside the package matches only the four archive CLIs (`backfill_r2_archive.py`, `inventory_2026_releases.py`, `rehearse_r2_archive.py`, `rehearse_r2_pg_restore.py`).
- Changed paths beyond the infra set: the contract, session log 08, `scripts/research/export_2026_holdout.py` and `tests/test_export_2026_holdout.py`, plus this log and the docs edits.
- `mkdocs build --strict` and `git diff --check` pass (final re-run recorded below).
- `infra/n1d-historical-backfill` is still `5d7d29d3`.

Nothing was pushed. No database, R2, secret or workflow was read or modified.
