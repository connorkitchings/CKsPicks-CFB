# E2 look 13 execution contract (machinery and outcome-blind validation)

- **Status:** Approved 2026-12-20 for implementation, outcome-blind preflight, synthetic-outcome rehearsal and validation only. Declaring, registering or scoring look 13, any real headline outcome, Phase F, 2026 data, Production or Neon changes and pushes are **not** authorized; scoring needs a separate explicit owner approval. The experiment ledger stays at 12 looks.
- **Date:** 2026-12-20

## Design

Option B, approved by the owner on 2026-12-20: the frozen specification is the [E2 feasibility contract, revision 2](../2026-12-19/e2-feasibility-contract.md) (SHA-256 `4ab6b9736063e437052d46e44f1aad4674c99c72fca05b5cbd3aeef0ef1c5c4e`), unchanged: joint I1–I3 hypothesis, separate `H_add`, δ = 0.03, `τ_M = 0.50`, `τ_I = 0.25`, fixed Holm family {`H_int`, `H_add`}, seasonal and early-week stability, placebo mechanics and requirements, Amendment 16 (reported only). The early-week stability finding is diagnostic only: no threshold changes and no further synthetic study.

The pre-declared power and sensitivity disclosure is the [supplement results](../2026-12-19/e2-synthetic-supplement-results.md) with its 2026-12-20 correction, and the published supplement stages (summary stage SHA-256 `9dd9d9bd5c9e6706ee631051e677808e40f7a3550afa8211f2109293b3efd519`). Interpretation rule: comparisons with the observed fitted adjustments 0.157 and 1.21 use the fixed-fold procedure F; prospective look 13 power, gate behavior and expected dispositions use the expanding-window procedure E. Additive 1.2 is a sensitivity scenario, not an estimate.

## Content

### Modules (new files only; no existing module is edited)

- `scripts/research/e2_look13_scoring.py`: pure scoring (`compute_look`).
- `scripts/research/e2_look13.py`: runner and CLI (`preflight`, `declare`, `score`, `report`), loaders, ledger registration.
- `scripts/research/e2_look13_rehearsal.py`: isolated-lab rehearsal on synthetic outcomes.
- Tests under `tests/research/test_e2_look13*.py`.

### Procedure and safeguards

1. **Training targets.** The expanding-window fits receive an outcome vector `y` for **every** structure row: the 2018, 2019 and 2021 training seasons (from the season-filtered training-target loader, 4,398 rows) and the 2022–2025 headline rows (5,996 rows from the headline loader). The 2,998 headline games alone are insufficient for the 2022 fold. `y` is built by key join on (season, game_id, is_home); any structure row without an outcome, any duplicate or any unmatched outcome raises.
2. **Procedure.** `e2_supplement_worker.expanding_predictions` (the procedure whose power was disclosed), then `e2_decisions.evaluate` with the shared index, SPA and MCS with V5 (`with_spa_mcs=True`), results by season and for weeks ≤ 4, FBS-vs-FCS counts, and the integrity map first.
3. **Amendment 16 record.** For each of the 20 `int_plc` and 20 `add_plc` fits, and for the aggregate control, the V5 gates on team score, margin and total. The aggregate is the mean of the 20 per-variant **losses** (per row for team score; per game for margin and total); predictions are never averaged before a loss is computed. Reported only; no governance question is decided here. Convention for "clears": on each of team, margin and total, the two-sided 95% season-week block interval of (V5 loss − fit loss) has a positive lower bound, no season is worse than V5 by more than 0.10, and weeks ≤ 4 are not worse.
4. **Receipt verification.** The preflight verifies every expected stage explicitly by name: the 11 completed feasibility stages (10 through `verify_currency`; the receipts-summary stage has no registered kind, so its manifest is read and hash-checked) and the 5 supplement stages (benchmark, declaration, study, reproduce, summary). The result must list exactly the expected set; a missing, extra or silently skipped stage, or any stale stage, is a stop.
5. **Order of operations.** `score` verifies the declaration, appends ledger look 13 (family `v6_e2_matchup_interaction`, refusing unless exactly 12 earlier looks exist), and only then calls the headline-outcome and V5 loaders. `preflight` and `rehearse` never call them. A second completed scoring is refused; `report` recomputes in memory and registers nothing.
6. **Sequence.** `preflight` → `rehearse` → [owner gate] `declare --authorized` → [owner gate] `score --authorized` → `report`.

### Stages and work directory

`e2-look13-preflight-<commit12>` and the rehearsal receipts, published to the local lab; work directory `/Users/connorkitchings/cfb_ratings_lab_v6/work/e2-look13/`; every command takes `--lab-root /Users/connorkitchings/cfb_ratings_lab_v6`.

### Acceptance (none relaxable)

Ledger 12 before and after; no headline-outcome loader called; no `outcomes.parquet` or `pairs.parquet` opened; feasibility contract SHA-256 unchanged; every expected stage verified current; preflight byte-identical on two runs; rehearsal receipts pass for every case and its decision equals the supplement's E record on shared synthetic data; tests and `make check` pass; the diff touches only new look 13 modules and tests, `docs/` and `session_logs/`.

## Index

Listed in [`docs/plans/index.md`](../index.md) under Current Execution.
