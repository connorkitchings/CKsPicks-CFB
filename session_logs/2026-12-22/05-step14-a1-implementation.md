# Session: Step 1.4 Amendment A1 offline implementation

## TL;DR

- **Worked On:** Offline implementation of Amendment A1: read-only lake reader with a held-object deny set, catalog resolution, Neon identity assertion, stricter class B and C, per-row market provenance, precision-aware forecast comparison, `universe_incomplete`, `--preflight`, snapshots, output partitions, Actions metadata.
- **Outcome:** Code and tests complete offline; source checklist and size estimate committed. Stopped at the credential provisioning gate. No R2, Neon, `gh api` or other live access.
- **Plan Contract:** [`game-coverage-inventory.md`](../../docs/plans/2026-12-21/game-coverage-inventory.md), Amendment A1
- **Approval / Status:** Approved 2026-12-22; A1 implementation In Progress (Phase 2 outside this session)
- **Blockers:** Owner must provision the read-only lake token
- **Next:** Owner creates the Cloudflare R2 Account token ("Object Read only", lake buckets only) and adds `CFB_R2_LAKE_READ_ACCOUNT_ID`, `CFB_R2_LAKE_READ_ACCESS_KEY`, `CFB_R2_LAKE_READ_SECRET_KEY` to the main checkout `.env`; then run `scripts/ops/run_scoped.py --scope inventory-read -- ... --preflight`

**tags:** ["step-1.4", "coverage-inventory", "amendment-a1", "credentials"]

## Context and Decisions

- Resumed preserved partial work from a prior session, rebased onto `dev` at `dc7ebcb1` (Codex docs commits touched none of the code).
- Several bucket variables may name the same bucket; the authorized set is the set of values.
- The deny set stores bare held keys and matches them in every authorized bucket.
- `retained_prekickoff` needs an explicit retained-snapshot policy; none is documented, so the default retains none.
- Neon connections must be the pipeline roles; Production is never inferred from `DATABASE_URL`.

## Work Completed

- Credential scope, lake reader (`coverage_lake.py`) with a single GET choke point, snapshot machinery, catalog resolution, Neon identity assertion, class B pin hashing, class C receipt checks, line tags, `market_total_column_missing`, three-way digest classification, `universe_incomplete`, CLI `--preflight`, partitions and manifest, Actions metadata (metadata only).
- Source checklist and synthetic size estimate (34.4 MiB for 9,900 games, so partitioning triggers).

## Files Modified

- `src/cks_picks_cfb/season/archive/coverage.py`, `coverage_sources.py`, new `coverage_lake.py`
- `src/cks_picks_cfb/ops/credential_scope.py`, `scripts/ops/inventory_game_coverage.py`
- Tests: credential scope, coverage logic, sources, lake, PostgreSQL, new CLI tests
- Docs: contract, roadmap, plans index, `evidence/a1-source-checklist.md`

## Validation

- [x] Coverage, credential, lake, PostgreSQL and CLI suites pass
- [x] `make check`, `uv run mkdocs build --strict` (see final gate)
- [x] `git diff --check`

## Amendments and Blockers

- Non-material notes recorded under A1 in the contract. The archive-bucket snapshot and the freeze receipt schema are open for Phase 2.

## Handoff Notes

- **Resume at:** Credential provisioning gate, then `--preflight`
- **Watch out for:** The first live read confirms the receipt schema assumption; never paste credential values into chat.
