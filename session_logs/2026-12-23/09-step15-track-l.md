# Session: Step 1.5 Track L (Stages 1 to 4, stop at G2)

## TL;DR

- **Worked On:** Ledger core, Neon `history` schema (migration 0031), outcome-blind adapters, storage measurement and a read-only live dry run.
- **Outcome:** Stages 1 to 4 done. Two dry-run passes byte-identical, Production write counters unchanged, disposable rebuild twice with equal counts and hashes. Stopped at G2.
- **Plan Contract:** [`docs/plans/2026-12-23/step15-game-history-ledger.md`](../../docs/plans/2026-12-23/step15-game-history-ledger.md) (amendment A3)
- **Approval / Status:** No live ledger write, no real conditional-create probe, no push.
- **Blockers:** G2 (owner): size budget, verified conditional create, real R2 probe authorization.
- **Next:** G2 decision, then Stage 5 in a fresh session.

**tags:** ["step-1.5", "track-l", "ledger", "g2"]

## Context and Decisions

- Segments are stored uncompressed (gzip bytes are not guaranteed identical across zlib builds; gzip ratio measured at 24%).
- Same run in several sources is one `forecast_recorded` plus several attestations; the release locator is not part of the forecast key.
- The Stage 1 writer runs a conditional-create probe once per writer; against real R2 that is a live write, so it belongs to the G2 preflight.
- Schedule population follows the Step 1.4 rule: only the registered map confirms a population, so all 775 games of 2026 are `unresolved`.
- The 56 original reproducibility games are inferred from legacy rows of class `live`; the count matches.
- Restoring the serving export from R2 wrote outcome-bearing CSVs into the scratchpad; they were deleted unread, and the adapter projects columns through the read policy.

## Work Completed

- `src/cks_picks_cfb/season/history/` (events, segments, manifests, finalization, ledger, read policy, projection, adapters), `scripts/ops/history_dry_run.py`, `history-read` credential scope, migration 0031.
- Evidence in `docs/plans/2026-12-23/evidence/track-l-dry-run/`.

## Validation

- [x] Focused tests, `make check`, `uv run mkdocs build --strict`, `git diff --check`, secret and local-path scan (see final report).

## Amendments and Blockers

- A3 recorded. Open: 11 games without original publication evidence, nine archived bundles without a catalog row, 2015-2024 quote ingestion undecided.

## Handoff Notes

- **Resume at:** G2, then Stage 5.
- **Watch out for:** nothing under `archives/game-history/v1/` may be deleted or rewritten; the lock is indefinite.
