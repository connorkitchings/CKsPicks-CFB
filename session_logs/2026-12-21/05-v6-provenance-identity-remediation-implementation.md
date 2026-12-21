# Session: V6 provenance and identity remediation implementation

## TL;DR

- **Worked On:** Implementing the approved provenance and identity remediation contract in worktree `connor/v6-provenance-remediation-impl`: amendment 24 with independent hash binding, gate v2, team-frame and identity-keyed outcome alignment, declaration binding, Production readback tool, outcome-blind rebuild inventory.
- **Outcome:** Code and amendment 24 are done and tested (full `tests/research`: all pass). Gate v2 on real evidence exits 1: 189 of 445 games proven (tier 1: 69, tier 2: 120), 251 metadata only (Weeks 9 to 12), 5 `UNCOVERED` (four Week 7 games, the Week 15 game). The declaration stays blocked.
- **Plan Contract:** [`docs/plans/2026-12-21/v6-provenance-identity-remediation-contract.md`](../../docs/plans/2026-12-21/v6-provenance-identity-remediation-contract.md)
- **Approval / Status:** Implemented and merged into local `dev` (`51d10666`); nothing scored, declaration not built, nothing pushed. Full `make check` not rerun since the final holdout test fix.
- **Blockers:** Production `season_release_history` returned 0 production rows for activations 1 to 15 (readback aborted by design); Weeks 9 to 12 rebuild lacks pinned input bytes that exist only in R2 (and needs a prior-weeks-only finals allowance); no legacy serving record found for four Week 7 games.
- **Next:** The five priorities below, starting with a full `make check`.

**tags:** ["research", "phase-f", "v6", "provenance", "implementation"]

## Disclosures

- During planning, two session-log lines printed Week 6 final scores and a 166-157-6 record; during Step 3, an identifier-only search of `session_logs/2026-10-14` printed three Week 6 early-game scores. Weeks 0 to 6 (329 games) are outside the 445-game population and already disclosed as exposed (amendment 22). No Week 7 to 15 result was seen. Afterward searches were count or file-name only.

## Work

- Preflight (start and end): ledger 13 entries, head `44a22a3d…`; parquet `5f9fc3f6…`, `a14b4e58…`; fit manifests `68867e9c…`, `c52287d1…`; no `phase-f/` directory; audit evidence reproduced byte-identically (`b9f752e1…`). The archive worktree status could not be checked from the isolated session (never touched).
- Amendment 24 registered (Markdown clause plus yaml mirror; pins `EXPECTED_PROTOCOL_YAML_SHA256`, `EXPECTED_PROTOCOL_MD_SHA256`, `EXPECTED_COMPARATOR_CLAUSE_SHA256`).
- Delegated to `worker-large` agents by file ownership: gate v2, Production readback, rebuild inventory, team frame, outcome alignment, declaration binding.
- Production readback ran once through `with_production_pipeline_env.sh` (restricted role, read-only transaction); it aborted at target verification with 0 live rows. A count-only diagnostic was added to the abort message and the same statements were rerun. No data beyond history rows 1 to 15 for the production environment was queried.
- Evidence: `docs/plans/2026-12-21/evidence/served-parity-gate-v2-2026-12-21.json` (`0d753a82…`), `rebuild-inventory-2026-12-21.json` (`a5b6d482…`), `production-readback-2026-12-21.json`; each generator run twice with identical hashes.
- The first commit message claimed the lab-root default fix; the edit had not applied, and was redone in a later commit.
- The first `make check` failed 3 tests in `tests/test_export_2026_holdout.py` (the rebuild inventory was an unclassified reader of the exceptions file); fixed by classifying it as `pin_integrity`, verified on that file only.
- The merge into local `dev` was done from the main checkout; the implementation worktree is kept on disk.

## Next session (resume point)

Resume in worktree `connor/v6-provenance-remediation-impl` (or a fresh worktree from `dev`). In order:

1. Rerun the full `make check`.
2. Investigate the Production release history discrepancy (restricted role saw 0 production history rows for activations 1 to 15); new Production reads need owner authorization.
3. Coordinate with Codex on recovering the historical R2 inputs for Weeks 9 to 12 (Codex takes over Gemini's infrastructure work during Gemini's quota reset).
4. Investigate legacy serving evidence for the four unresolved Week 7 games.
5. Resolve the remaining provenance gaps before the Phase F declaration.

Constraints carried forward: preserve frozen forecasts, ledger entries, registered thresholds and the 445-game population; no declaration, scoring, production change or push until the gaps are resolved and the owner authorizes.
