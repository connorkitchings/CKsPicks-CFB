# Session: Step 1.5 Track P live preservation (P4 and P5)

## TL;DR

- **Worked On:** Live write of the legacy Neon forecast export to R2, independent verification, restore rehearsal and idempotency checks.
- **Outcome:** Export `legacy-neon-forecasts-d7f291aa5816be0a` (7 objects, 1,965,875 bytes) preserved under `archives/game-history/v1/`; every check passed. Track P accepted.
- **Plan Contract:** [`docs/plans/2026-12-23/step15-game-history-ledger.md`](../../docs/plans/2026-12-23/step15-game-history-ledger.md)
- **Approval / Status:** G1 granted by the owner (Indefinite Bucket Lock confirmed). Contract stays `In Progress` for Track L onward; amendment A2 recorded.
- **Blockers:** None.
- **Next:** Track L in a fresh session. Not started.

**tags:** ["step-1.5", "track-p", "r2", "preservation"]

## Context and Decisions

- Neon and R2 credentials never shared a process (`archive-write`, `archive-read` and `legacy-forecast-read` scopes).
- Added `--restore`, `--bucket-snapshot`, `--snapshot-diff` and a stdlib-only verifier (`scripts/ops/verify_legacy_forecast_archive.py`).
- Local copy kept read-only in the main checkout's `artifacts/backups/legacy-neon-forecasts/`.

## Work Completed

- Preflight, S0, write (lock probe `locked`), S1 (exactly the 7 keys), readback, restore from R2, stdlib verification, disposable PostgreSQL restore, Neon re-query (manifest byte-identical, counters unchanged), idempotent rerun, S2 equal to S1.
- Evidence in `docs/plans/2026-12-23/evidence/track-p-live/`. Documented the unchecked 714 + 32 split and the missing legacy standard deviations (point forecasts are complete).

## Files Modified

- `src/cks_picks_cfb/season/archive/legacy_forecasts.py`, `scripts/ops/legacy_forecast_preservation.py`, `scripts/ops/verify_legacy_forecast_archive.py`, `tests/test_season_archive_legacy_forecasts.py`
- Contract, plan index, evidence directory.

## Validation

- [x] Live checks as listed above.
- [x] Focused tests, `make check`, `uv run mkdocs build --strict`, `git diff --check` (see final report).

## Amendments and Blockers

- A2 in the contract. No push, no Track L.

## Handoff Notes

- **Resume at:** Track L.
- **Watch out for:** nothing under `archives/game-history/v1/` may be deleted or rewritten; the lock is indefinite.
