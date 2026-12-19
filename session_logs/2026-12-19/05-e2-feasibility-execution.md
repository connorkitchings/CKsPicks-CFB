# Session: E2 non-scoring feasibility implementation and execution

## TL;DR

- **Worked On:** Implemented and executed the E2 non-scoring feasibility contract (revision 2): loaders and selective stage reader, point-in-time measurements, reliability, historical verification and leakage receipts, 40 placebo derangements, the 2022-fold fits, the synthetic sensitivity study and the receipts summary.
- **Outcome:** All 15 acceptance criteria pass and no stop condition was reached. Recommendation for look 13: revise before proceeding, because the fitted interaction effect (RMS 0.157 points per team score) is about 23 to 36 times below what δ = 0.03 implies and the synthetic study shows look 13 could not establish an effect above δ at that scale.
- **Plan Contract:** [`docs/plans/2026-12-19/e2-feasibility-contract.md`](../../docs/plans/2026-12-19/e2-feasibility-contract.md) (revision 2, unchanged; SHA-256 `4ab6b973…5c4e`), results in [`e2-feasibility-results.md`](../../docs/plans/2026-12-19/e2-feasibility-results.md).
- **Approval / Status:** Owner approved the contract and the plan for non-scoring execution on 2026-12-19, including the r_S clarification and the four safeguards. Look 13, Phase F, 2026 data, Production changes and pushes are not authorized.
- **Blockers:** None.
- **Next:** Owner decision on look 13 (proceed, revise or defer). Branch `connorkitchings/e2-feasibility` is local only; nothing was pushed.

**tags:** ["research", "e2", "feasibility", "matchup-interaction"]

## Context and Decisions

- Pinned the contract commit and SHA-256, the review blob, eight external rule files (unchanged since `77c6b20e`), the Phase E verify-history receipt and the ledger count (12) before any run.
- Recorded the owner's r_S clarification in the results document before the first real measurement run; it never triggered (minimum r_S 0.278).
- Built a selective verified stage reader so the Phase D parent stage's `outcomes.parquet` and `pairs.parquet` are refused before any storage access; audited each reused loader for eager sibling reads.
- Fixed one implementation defect before any real stage was published: the sack flag matched any play text containing "sack"; the contract's check is on plays coded Sack.
- Rebuilt the real chain once at the final code commit after `e2_feasibility.py` changed, per the receipt-currency rule; later additions went into separate modules so no stage went stale.

## Work Completed

- Modules: `e2_measurements`, `e2_layer`, `e2_placebo`, `e2_decisions`; scripts: `e2_feasibility` (loaders, guard, commands), `e2_history`, `e2_synthetic` and worker, `e2_summary`; tests for each.
- Real stages: measurements, reliability, derangements, fold-2022, history; synthetic benchmark, declaration, study, reproduction and summary; receipts summary. SHA-256 values are in the results document.

## Files Modified

- `src/cks_picks_cfb/ratings_lab/e2_measurements.py`, `e2_layer.py`, `e2_placebo.py`, `e2_decisions.py` — new.
- `scripts/research/e2_feasibility.py`, `e2_history.py`, `e2_synthetic.py`, `e2_synthetic_worker.py`, `e2_summary.py` — new.
- `tests/ratings_lab/test_e2_*.py`, `tests/research/test_e2_*.py` — new.
- `docs/plans/2026-12-19/e2-feasibility-results.md` — new; `docs/plans/index.md` — row updated.

## Validation

- [x] `uv run pytest tests/ratings_lab/test_e2_*.py tests/research` — see the results document for the final counts.
- [x] Every real stage current at HEAD under `verify-currency`; ledger count 12.
- [x] `make check` passed (ruff, contracts, quality registry, pytest, mkdocs strict, web lint/typecheck/tests/build) on the final tree.
- [x] `git diff --check` clean; the diff touches only the new E2 modules and tests, `docs/` and `session_logs/`; no pinned file changed.
- [x] Ledger still holds 12 looks.
