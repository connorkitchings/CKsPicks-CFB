# Session: Step 1.5 Track P legacy forecast preservation (P1 to P3)

## TL;DR

- **Worked On:** Track P discovery, export tool and dry run for legacy forecasts held only in Production Neon.
- **Outcome:** Tool built and tested; live discovery and two byte-identical exports done; restore reproduces digests and counts. No R2 write.
- **Plan Contract:** [`docs/plans/2026-12-23/step15-game-history-ledger.md`](../../docs/plans/2026-12-23/step15-game-history-ledger.md)
- **Approval / Status:** In Progress. Amendment A1 recorded. Stopped at G1.
- **Blockers:** G1: owner adds an Indefinite Bucket Lock on `archives/game-history/v1/` (O3), then approves the P4 write.
- **Next:** After G1, run `--preflight-write` then `--write` then `--verify` (P4), then the evidence commit (P5).

**tags:** ["step-1.5", "track-p", "preservation", "neon"]

## Context and Decisions

- Scope per A1: `prediction_runs` and `predictions` in full, `games` projected (no market lines), Production only.
- Discovery stopped once on seven unlisted JSONB key paths (key names only); the owner approved all seven and they were added to the allowlist.
- Snapshot id and timestamps live only in `receipt.local.json`; blobs, metadata and manifest are deterministic.

## Work Completed

- Credential scope `legacy-forecast-read`; library, CLI (`--discover`, `--export`, `--preflight-write`, `--write`, `--verify`), game-history R2 prefix, 74 tests.
- Live discovery and two exports; evidence in `docs/plans/2026-12-23/evidence/track-p-dry-run/`.

## Files Modified

- `src/cks_picks_cfb/season/archive/legacy_forecasts.py`, `scripts/ops/legacy_forecast_preservation.py`, `tests/test_season_archive_legacy_forecasts.py` — new.
- `src/cks_picks_cfb/ops/credential_scope.py`, `tests/test_credential_scope.py`, `src/cks_picks_cfb/season/archive/r2_store.py` — scope and prefix.
- Contract, plan index, evidence directory.

## Validation

- [x] `uv run pytest tests/test_season_archive_legacy_forecasts.py tests/test_credential_scope.py tests/test_season_archive*.py -q` (627 passed)
- [x] Two exports byte-identical; Neon counters unchanged; disposable restore equal.
- [x] `make check`, `uv run mkdocs build --strict`, `git diff --check` (see final report)

## Amendments and Blockers

- Amendment A1 in the contract. Real R2 and the lock were never touched.

## Handoff Notes

- **Resume at:** G1, then P4.
- **Watch out for:** `--write` and `--verify` run in separate processes from Neon (scopes `archive-write`, `archive-read`); confirm the lock before `--write`.
