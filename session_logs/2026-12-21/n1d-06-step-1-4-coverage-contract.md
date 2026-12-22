# Session: Step 1.4 game-level coverage inventory contract

## TL;DR

- **Worked On:** Wrote the Step 1.4 contract, `docs/plans/2026-12-21/game-coverage-inventory.md` (Status: Proposed).
- **Outcome:** Planning only. No Neon or R2 access, no writes, no pruning, no code, no push.
- **Next:** Owner review of the contract; then Phase 0 (owner adds the prefix lock rule and authorizes the CSV preservation write).

## Owner answers (recorded as proposed decisions)

- **E1, season scope:** per-game forecast coverage for 2026 only; 2015-2019 and 2021-2025 cover identity, results, lines and raw inputs; research backtests listed as reconstructions; 2020 excluded; 2012-2014 have no game universe.
- **E2, Phase F held sources:** the Weeks 9-12 R2 objects (D3) and the Production `season_release_history` read (D5) get HEAD or List existence checks only.
- **E3, CSV preservation:** sibling prefix `archives/serving-row-exports/v1/`, raw bytes keyed by SHA-256 with a manifest, separate prefix-scoped Indefinite Bucket Lock added by the owner, write separately approved.
- **E4, Neon access:** pipeline Keychain wrappers under server-enforced read-only (N1d D4 precedent).

## Edits

- New contract; roadmap Step 1.4 row and Next action updated; one row added to `docs/plans/index.md`.
- No decision-log entry until the owner approves the contract.
