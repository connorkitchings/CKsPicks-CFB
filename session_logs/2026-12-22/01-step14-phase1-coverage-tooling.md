# Session: Step 1.4 Phase 1, credential isolation and offline game-coverage tooling

## TL;DR

- **Worked On:** Step 1.4 Phase 1 of the game-coverage contract: a credential-isolation prerequisite, then the offline coverage module, its source adapters, the CLI and tests.
- **Outcome:** Restricted credential scopes now exist and the five archive and inventory CLIs enforce them. The coverage tooling builds a per-game inventory with unique-game and overlapping-group matrices, conflict detection and an outcome-blind scanner. It was run only against synthetic data, a fake R2 and a disposable PostgreSQL.
- **Plan Contract:** [`docs/plans/2026-12-21/game-coverage-inventory.md`](../../docs/plans/2026-12-21/game-coverage-inventory.md)
- **Approval / Status:** Owner approved the Phase 1 plan with seven refinements on 2026-12-22. Phase 1 is done. No live access happened.
- **Blockers:** None for Phase 1. Phase 2 needs owner authorization of the read access.
- **Next:** Owner authorizes the Phase 2 read access listed in contract section 10.

**tags:** ["step-1.4", "coverage", "credential-isolation", "offline"]

## Context and Decisions

- `data/base.py` calls `load_dotenv()` at import time and the archive modules import it transitively, so any archive process gains the main checkout's whole `.env`. `data/base.py` was left unchanged. The opt-in scopes (`scripts/ops/run_scoped.py`) build the environment before the child interpreter starts, set `PYTHON_DOTENV_DISABLED=1`, and read `.env` without interpolation. The CLIs also fail closed with exit code 2 when a scope is set and an out-of-scope credential or an enabled dotenv is present.
- The "minimal environment" statements in N1d-04b, N1d-04c and N1d-08 did not hold at process level. Those read steps were read-only by code path (`reader_from_env` only, and no database connection exists in them). Their receipts and sanitization scans stand and were not edited.
- The universe is every FBS-involved game with a `fbs_fbs` or `fbs_fcs` population tag, reported separately.
- The existing `lake.read_dataset()` loads whole datasets, so it is not used for outcome-bearing data. A hash-verified reader projects allowlisted columns, and outcome presence comes from an isolated null mask that returns only `game_id -> bool`.
- Completeness of absence is per source. Global `MISSING` needs every applicable source completely inspected. Phase 1 therefore never derives `MISSING` in the real adapters, because the unmounted data root and Actions artifacts are always unverifiable.
- A different full-row digest is not a conflict. Forecasts are compared inside one model, cutoff, market snapshot and orientation group; other differences are listed as legitimate differences.

## Work Completed

- Credential scopes: `offline`, `archive-read`, `archive-write`, `restore-rehearsal`, `inventory-read`. No scope carries lake credentials.
- `coverage.py` (pure logic), `coverage_sources.py` (adapters, the only I/O boundary) and `scripts/ops/inventory_game_coverage.py` (offline mode, and a gated live mode run only against fakes).
- The new PostgreSQL suite runs in the database CI job with the zero-skip assertion and is ignored by the general job.
- Two synthetic samples, both marked `SYNTHETIC` and validated by the scanner.

## Files Modified

- `src/cks_picks_cfb/ops/credential_scope.py`, `scripts/ops/run_scoped.py`: scopes and runner.
- `scripts/ops/{preserve_serving_exports,backfill_r2_archive,rehearse_r2_archive,rehearse_r2_pg_restore,inventory_2026_releases}.py`: scope enforcement before any other project import.
- `src/cks_picks_cfb/season/archive/coverage.py`, `coverage_sources.py`, `scripts/ops/inventory_game_coverage.py`: coverage tooling.
- `tests/test_credential_scope.py`, `tests/coverage_fixtures.py`, `tests/test_season_archive_coverage_logic.py`, `tests/test_season_archive_coverage.py`, `tests/test_season_archive_coverage_pg.py`.
- `pyproject.toml`, `uv.lock` (`python-dotenv>=1.2.0`), `.github/workflows/ci.yml`.
- Docs: the contract, decision log, roadmap, plans index and this log.
- `session_logs/2026-12-22/01-step14-phase1-synthetic-coverage-sample.json` and `...-fixture-world.json`: synthetic outputs.

## Validation

See the results recorded in the final report of this session; test counts: credential scope 29, coverage logic 57, coverage sources and CLI 38, coverage PostgreSQL 9 (all executed, none skipped).

## Amendments and Blockers

- None. Known adapter caveats for Phase 2: class B is derived only from archive manifests; class C is never claimed because the freeze receipt object is not fetched; lake line tags are by dataset; the `betting_lines` total column name is unverified; forecast digests use 6 decimals and could show false divergence from served rounding.

## Handoff Notes

- **Resume at:** Phase 2, after owner authorization.
- **Watch out for:** Run every Phase 2 command through `scripts/ops/run_scoped.py --scope inventory-read`. The scoped child needs `cks_picks_cfb` importable without `PYTHONPATH`, so use `uv run`.
