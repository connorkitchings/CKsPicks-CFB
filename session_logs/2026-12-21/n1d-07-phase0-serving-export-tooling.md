# N1d-07: Phase 0 serving-row export preservation tooling (offline)

- **Date:** 2026-12-21 (session ran 2026-12-22)
- **Branch:** `connor/phase0-serving-exports`, from `dev` `580e1380`
- **Authorization:** local implementation and offline validation only. No Cloudflare change, no live R2 or Neon access, no archive write, no pruning, no change to the original export, V6, scoring, deployment or push.

## What was done

- Approved the [Step 1.4 contract](../../docs/plans/2026-12-21/game-coverage-inventory.md) with Codex refinements R1 to R8 and recorded them in the decision log, roadmap and plans index.
- `r2_store.py`: new `serving_exports` mode bound to `archives/serving-row-exports/v1`, a `_single_part_only_mode()` helper (canonical behavior unchanged), mode gates in both directions, and create-only raw-object methods (`put_serving_export_object_once`, `read_serving_export_object`, `list_serving_export_keys`, `probe_serving_export_lock`).
- `serving_exports.py`: pinned preflight of all 57 files, sensitive-content scan, canonical manifest, ordered preserve (sentinel, lock probe, blobs, manifest, commit marker), readback and restore.
- `scripts/ops/preserve_serving_exports.py`: `--dry-run` (default), `--confirm-serving-export-write`, `--verify-only`, `--restore-to`.
- `tests/test_season_archive_serving_exports.py`: 60 offline tests with the existing fake R2.

## Validation

- Archive suites (new file plus the six existing suites): 157 passed, 0 skipped (the PostgreSQL restore tests ran).
- `make check`: ruff format and lint, contracts, full pytest (5307 passed, 39 skipped), `mkdocs --strict`, web lint, typecheck, publication tests and noon-dispatch tests passed. `npm run build` could not run cleanly in the worktree: the worktree has no `node_modules`, and a temporary symlink to the main checkout's `node_modules` made Turbopack reject the root. No file under `web/` changed. The symlink was removed.
- Dry run against the real export (receipt `n1d-07-serving-export-preflight.json`): 57 of 57 files match their pins (52 committed, 5 baseline), 278,414,281 B of CSV plus 36,391 B auxiliary, largest file 49,684,811 B, sensitive scan clean, 57 unique blobs, manifest SHA-256 `03587bd5…ed53`, 60 planned keys. No credentials or network.
- `shasum -a 256` over the original 57 files before and after the dry run: identical.
- `git diff --check` clean; no `/Users/`, `/Volumes/` or secret matches in new files other than scanner patterns and synthetic test fixtures.

## Not done (gated)

1. Owner adds the Bucket Lock rule `serving-row-exports-v1-indefinite` on prefix `archives/serving-row-exports/v1/` (Indefinite) in bucket `cks-picks-cfb-archive`.
2. Owner authorizes the live preservation write. The run proceeds only if the sentinel probe returns `409`.
