# Session: Step 1.5 G3 readiness and Track O planning

## TL;DR

- **Worked On:** Guarded Production tooling for migration 0031 and the history load, the Track O draft and the G3 package.
- **Outcome:** Offline readiness complete. G3 awaits the owner. No Production connection, remote write or push.
- **Plan Contract:** [`Step 1.5`](../../docs/plans/2026-12-23/step15-game-history-ledger.md), amendment A6.
- **Approval / Status:** Owner approved offline work only (Parts 1 to 3). Contract stays In Progress.
- **Blockers:** None offline. Neon role settings and Keychain URL options are only testable after G3.
- **Next:** Owner decides G3 ([package](../../docs/plans/2026-12-23/evidence/track-l-g3/README.md)), then separately G4a ([Track O](../../docs/plans/2026-12-24/step15-track-o-outcomes.md)).

**tags:** ["step-1.5", "neon", "migration", "planning"]

## Context and Decisions

- Production identity is pinned as a digest taken from local `.env` configuration, not from the connection under test.
- Production reports PostgreSQL 18.7 and local tests used 14, so PostgreSQL 18.7 binaries from Maven Central were unpacked into a temporary directory (not installed). The owner approved the download after it was first blocked by the permission classifier.
- Neon's public documentation was read to check what capacity information it exposes.

## Work Completed

- Production-only migration guard and runner with offline ledger check, preflight, load and verify.
- Independent review; two must-fix and three should-fix findings fixed and re-verified.
- Track O draft, including the 2025 gap: 934 registered games, 794 in the ledger, 46 postseason FBS-vs-FBS and 94 FBS-vs-FCS schedule-only.

## Files Modified

- `src/cks_picks_cfb/db/production_history.py`, `src/cks_picks_cfb/db/migrations.py`
- `scripts/pipeline/migrate_db.py`, `scripts/ops/history_production.py`
- `tests/test_season_history_production.py`
- Step 1.5 contract, G3 package, Track O plan, plans index, roadmap

## Validation

- [x] `make check` on commit `ba26b5df` (6266 passed, 21 skipped); history and migration tests also on PostgreSQL 18.7
- [x] `git diff --check`, strict MkDocs, evidence scan

## Amendments and Blockers

- A6 added to the Step 1.5 contract.

## Handoff Notes

- **Resume at:** the G3 decision.
- **Watch out for:** run Production commands from a clean checkout of the named commit; fetch and repeat the compatibility check first.
