# Session: Implement N1a Local Prepared-Release Archive Package

## TL;DR

- **Worked On:** Implementation and verification of the `N1a` library-only local prepared-release archive package (`src/cks_picks_cfb/season/archive/`) and its synthetic test suite (`tests/season_archive_fixtures.py`, `tests/test_season_archive_local.py`).
- **Outcome:** Implemented all 9 package modules and 30 unit/integration/concurrency/security/recovery tests inside `.worktrees/n1a-local-release-archive` (`infra/n1a-local-release-archive`, contract commit `403e7e9e`, implementation commit `43965954`) with zero edits to any existing baseline file and all 8 validation gates passing (plus `409 passed` across 10 season/archive suites).
- **Plan Contract:** [`docs/plans/2026-12-19/n1a-local-release-archive.md`](../../docs/plans/2026-12-19/n1a-local-release-archive.md)
- **Approval / Status:** `Implemented` (owner approved contract on 2026-12-19)
- **Blockers:** `None`
- **Next:** Keep `infra/n1a-local-release-archive` isolated until the owner coordinates integration into `dev` after concurrent V6 E2 research completes; proceed to `N1b` planning when authorized.

**tags:** ["implementation", "infrastructure", "archive", "n1a"]

## Context and Decisions

- Executed exclusively inside isolated git worktree `.worktrees/n1a-local-release-archive` on branch `infra/n1a-local-release-archive` from baseline `f885c677` without touching the root worktree, `.worktrees/connorkitchings-e2-supplement-review`, Neon, Cloudflare R2, research lab directories, `artifacts/season/`, or 2026 datasets.
- Reused pure functions from `cks_picks_cfb.season.{manifest,projection_common,verification,release}` and `cks_picks_cfb.charts.reconciliation` strictly via read-only imports with zero baseline modifications.
- Preserved all `N1a` architectural invariants:
  - Five-level identity separation (`run_id`, encoding-independent raw-content `bundle_id` / `bundle_sha256`, serving/scientific digests, `archive_manifest_sha256`, environment `release_id` bindings, and deterministic `event_id`).
  - Write-once atomic `os.link` publication protocol (`blobs/sha256/...` $\rightarrow$ `runs/<season>/<run_id>/scientific-identity.json` claim $\rightarrow$ `bundles/<bundle_id>/archive-manifest.json` $\rightarrow$ commit-point `runs/<season>/<run_id>/bundles/<bundle_id>.json` $\rightarrow$ mandatory `verify_archive_bundle(..., require_registered=True)` readback).
  - Three-way run-difference classifier separating Class A (exact allowlisted local-URI metadata only, refused by default when `allow_uri_variant=False`), Class B (`correction_report` or non-allowlisted control provenance, always refused in `N1a`), and Class C (scientific/serving payload divergence, unconditionally refused).
  - Narrow `N1a` capabilities (`EXACT_PREPARED_PRESERVATION`, `SERVING_PAYLOAD_VERIFIED`) and two-tier `TrustedArchiveAnchor` verification distinguishing `SELF_CONSISTENT_UNANCHORED`, content-tier `AUTHENTICATED`, and `archive_manifest_sha256`-pinned manifest-representation authentication.
  - Bounded streaming `gzip` (`compresslevel=6`, `mtime=0`) with runtime `zlib` version recording, legitimate cross-encoder representation reuse without overwrite, strict duplicate-key/non-finite-rejecting JSON parsing, bounded Parquet `PAR1` + footer inspection, `dir_fd` + `O_NOFOLLOW` symlink/traversal defenses, and tracked temporary staging cleanup.

## Work Completed

- Implemented Task 1 (`errors.py`, `contracts.py`, `identity.py`): typed exception hierarchy, versioned `INVENTORY_SPEC_V1` (16 `output_refs` + 2 control files + conditional pinned `score_reconciliation_exceptions`), `ArchiveResourceLimits`, strict JSON parser/serializer, five-level identity derivation, and exact URI-allowlist scrubber / 3-way classifier.
- Implemented Task 2 (`fs_safety.py`, `codecs.py`, `store.py`): `dir_fd` + `O_NOFOLLOW` traversal and regular-file streaming with `fstat` stability assertions, `TempStagingTracker`, write-once `os.link` publication, deterministic single-pass `gzip` compression and bounded streaming decompression, and `ArchiveStoreReader` / `ArchiveStoreWriter` protocols backed by `LocalArchiveStore` and `ReadOnlyArchiveStore`.
- Implemented Task 3 (`verifier.py`, `builder.py`, `__init__.py`): `create_prepared_archive()`, `bind_release_to_bundle()`, `inspect_archive_bundle()`, `verify_archive_bundle()`, `resolve_run_bundle()`, and transactional `extract_archive_bundle()`.
- Implemented Task 4 (`tests/season_archive_fixtures.py`, `tests/test_season_archive_local.py`): synthetic prepared-run builders across `core_v1`, `charts_v1`, `charts_v2` (pre-`0029` and post-`0029`), `charts_v3`, `resume_v1`, and `resume_v2` (18-file and 19-file), plus 30 end-to-end positive, negative, multi-process `spawn` concurrency, interruption/recovery, corruption, symlink/poisoned-URI, trust-anchor, large-fixture, resource-limit, and byte-exact recovery tests.

## Files Modified

- `src/cks_picks_cfb/season/archive/errors.py` — Typed archive exception hierarchy.
- `src/cks_picks_cfb/season/archive/contracts.py` — Data contracts, narrow capabilities, resource budgets, trust anchor, and versioned `INVENTORY_SPEC_V1`.
- `src/cks_picks_cfb/season/archive/identity.py` — Strict JSON parser, five-level identity derivation, and 3-way difference classifier.
- `src/cks_picks_cfb/season/archive/fs_safety.py` — Race-resistant `dir_fd` + `O_NOFOLLOW` filesystem operations, `TempStagingTracker`, and write-once `os.link` helpers.
- `src/cks_picks_cfb/season/archive/codecs.py` — Deterministic `gzip` encoder and bounded streaming decompressor with runtime `zlib` metadata.
- `src/cks_picks_cfb/season/archive/store.py` — `ArchiveStoreReader` / `ArchiveStoreWriter` protocols, `LocalArchiveStore`, and `ReadOnlyArchiveStore`.
- `src/cks_picks_cfb/season/archive/verifier.py` — Bounded Parquet/JSON candidate validator, streaming verifier, two-tier `TrustedArchiveAnchor` authentication, run resolver, and transactional extractor.
- `src/cks_picks_cfb/season/archive/builder.py` — `create_prepared_archive()` atomic 5-step publication protocol with cross-encoder reuse and `bind_release_to_bundle()`.
- `src/cks_picks_cfb/season/archive/__init__.py` — Public library API exports.
- `tests/season_archive_fixtures.py` — Synthetic prepared-run builders across `core_v1`..`resume_v2` and large multi-frame bundles.
- `tests/test_season_archive_local.py` — 30-test validation suite covering all required scenarios.
- `docs/plans/2026-12-19/n1a-local-release-archive.md` — Updated contract status to `Implemented` and recorded mechanical notes.
- `session_logs/2026-12-19/n1a-02-implement-local-release-archive.md` — Implementation session log.

## Validation

- [x] `PYTHONPATH=src:. /Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/pytest -q tests/test_season_archive_local.py` (`30 passed`)
- [x] `PYTHONPATH=src:. /Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/pytest -q tests/test_season_verification.py tests/test_season_projection_common.py tests/test_season_release.py` (`251 passed`)
- [x] `/Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/ruff check src/cks_picks_cfb/season/archive tests/season_archive_fixtures.py tests/test_season_archive_local.py` (`All checks passed!`)
- [x] `/Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/ruff format --check src/cks_picks_cfb/season/archive tests/season_archive_fixtures.py tests/test_season_archive_local.py` (`11 files already formatted`)
- [x] `PYTHONPATH=src:. /Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/python contracts/validation.py` (`Contracts validation passed.`)
- [x] `PYTHONPATH=src:. /Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/python -m cks_picks_cfb.quality --verify-registry` (`{"checks": 32, "problems": []}`)
- [x] `PYTHONPATH=src:. /Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/mkdocs build --strict -d /tmp/n1a-mkdocs-impl-check`
- [x] `git diff --check` and `git status --short` (zero baseline file edits, zero untracked temporary leftovers)

## Amendments and Blockers

- Mechanical notes recorded in [`docs/plans/2026-12-19/n1a-local-release-archive.md`](../../docs/plans/2026-12-19/n1a-local-release-archive.md) (`pinned/<ref["uri"]>` restore namespace for conditional `score_reconciliation_exceptions` and `lstat`-first Darwin symlink classification on `O_DIRECTORY | O_NOFOLLOW`). Zero material amendments and zero blockers.

## Handoff Notes

- **Resume at:** Local git commit on `infra/n1a-local-release-archive`, then `N1b` planning once ready to integrate immutable R2 archive transport rehearsal.
- **Watch out for:** Do not merge `infra/n1a-local-release-archive` into `dev` while concurrent V6 E2 research is active, and do not push without explicit owner direction.
