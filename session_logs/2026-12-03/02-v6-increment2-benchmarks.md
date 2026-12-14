# Session: V6 increment 2, simple benchmarks implemented and scored

## TL;DR

- **Worked On:** implemented, preflighted and scored the scores-only ridge and Elo reference forecasts.
- **Outcome:** both looks are scored (ledger looks 3 and 4). On FBS-vs-FBS games, ridge totals beat V5 on both windows (+0.78 and +0.65 MAE). Ridge margins tied V5 and lost to P3. Elo probability tied P1 early and was worse on 2022–2025. These are reference levels for increment 4; nothing advances.
- **Plan Contract:** [`docs/plans/2026-12-02/simple-benchmarks.md`](../../docs/plans/2026-12-02/simple-benchmarks.md)
- **Approval / Status:** the owner approved implementation and isolated historical scoring on December 3 at `816cfa5c`. After the early look, the owner approved restricting the integrity rule to FBS-vs-FBS before the headline look. The contract is now **Implemented**.
- **Blockers:** None.
- **Next:** Increment 3's measurement screen, after the December 13 close and explicit owner approval. Increment 4 consumes the two benchmark `predictions.parquet` files by SHA-256.

**tags:** ["research", "v6", "benchmarks", "ledger"]

## Context and Decisions

- Work ran on branch `connorkitchings/v6-increment2-scoring` in `.worktrees/connorkitchings-v6-increment2-scoring`, off `dev` at `816cfa5c`. Storage was the local mirror only (`CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6`, no `CFB_R2_LAB_*`). The one Preview lake read was the read-only neutral-site build.
- Implementation was split across two parallel workers with a fixed interface:
  - `scripts/research/simple_benchmark_models.py`: pure model logic.
  - `scripts/research/simple_benchmarks.py`: inputs, the neutral-site build, preflight, power, scoring and metrics.
- **Neutral-site extra key.** After the postseason exclusions, the second neutral source still held one regular-season key outside the 8,520: 2024 game `401640992`, App State vs Liberty, not played. The primary lake marks it not completed, and the crosswalk population is defined as the lake's completed regular-season games. The join therefore also excludes keys the lake marks as not regular or not completed, and lists them in the receipt. Recorded as a dated mechanical amendment.
- **Write order.** `score` writes `predictions.parquet` and `fits.parquet` before `metrics.json`, so a metrics failure after the ledger entry cannot lose the registered fits.
- **Integrity flag after the early look.** The control beat the training mean on FBS-vs-FCS team and margin MAE. The saved fits ruled out leakage. The edge was the home coefficient learning the current season's home margin among games already played. Early-season pools are dominated by FBS-home-vs-FCS games (correlation 0.92 with that share), and the season-constant training mean cannot follow that. The owner chose to amend the rule to FBS-vs-FBS before the headline look. The amendment is interpretive only: the runner and module hashes are unchanged, and `metrics.json` still carries the original all-population flag.

## Work Completed

- Commit `839fbecb`, `feat(research): implement scores-only ridge and Elo benchmark runner`: both modules, their tests, and the contract marked In Progress.
- **Neutral-site stage** `simple-benchmarks-neutral-site-773ee2b62d74694a` (`0c926e5f…`): all 8,520 keys verified, 0 unknown, 0 conflicts. The lake refs match the crosswalk pins.
- **Preflight stage** `simple-benchmarks-preflight-839fbecbee6e` (`8f8a9244…`), all receipts passing:
  - the variance recipe, early V5 parity and early lineage, all with gap 0.0
  - P1 0.5612 / 0.1913 on 2,264 games
  - P3 copy and parity 0.0 on 3,483 keys
  - 152 eligible cutoffs, synthetic invariance, and 24 input hashes
- **Power proxy:** the total-MAE row reproduced Increment 1's numbers exactly.
- Commit `ee58a69b`, `docs(research): declare simple-benchmark scoring and record preflight receipts`: the declaration, the amendments and `conf/research/offseason_2027/simple_benchmarks.json`.
- **Look 3:** `simple-benchmarks-early-ee58a69bd768`.
- Commit `7db29313`, `docs(research): restrict benchmark integrity rule to FBS-vs-FBS before headline look`.
- **Look 4:** `simple-benchmarks-headline-7db2931302ce`.
- **Results** in the contract, plus the roadmap Increment 2 row, the exposure rows and the plan index row.

## Files Modified

- `scripts/research/simple_benchmark_models.py`: the ridge, Elo and permuted-control forecasters and the synthetic invariance check.
- `scripts/research/simple_benchmarks.py`: the runner, with `build-neutral-site`, `preflight`, `power` and `score`.
- `tests/test_simple_benchmark_models.py`, `tests/test_simple_benchmarks.py`: synthetic tests.
- `conf/research/offseason_2027/simple_benchmarks.json`: the pinned stages and module hashes.
- `docs/plans/2026-12-02/simple-benchmarks.md`: status, the declaration, receipts, amendments and Results.
- `docs/planning/v6-roadmap.md`, `docs/plans/index.md`: the Increment 2 decision and exposure rows.

## Validation

- [x] `uv run pytest tests/test_simple_benchmark_models.py tests/test_simple_benchmarks.py tests/test_pooled_team_score_totals.py tests/test_verify_v5_total_replay.py tests/ratings_lab/test_ledger.py`: 96 passed.
- [x] `uv run ruff check .`: clean.
- [x] **Saved outputs only:**
  - `ledger.read_all` verifies 4 looks; this family added exactly looks 3 and 4.
  - Stage children verify through `stage_at`.
  - Counts are 2,542 / 2,199 and 3,483 / 2,998, and every prediction is finite.
  - Module hashes match the config and `git show` at each look's commit.
  - Input files match their hashes.
  - No weekly fit used a score available after its cutoff.
- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`

## Amendments and Blockers

- **Mechanical, December 3, before scoring:**
  - weekly ridge fits are anchored on the preseason state
  - the FCS opponent class comes from the team lists; all opponents are `fcs`
  - lake-unplayed keys are excluded in the neutral join
  - window history caps and the write order
- **Integrity rule restricted to FBS-vs-FBS:** approved by the owner after the early look and before the headline look, and disclosed as made after seeing results.

## Handoff Notes

- **Resume at:** Session complete. Nothing is pushed; `dev` holds every commit.
- **Watch out for:** FBS-vs-FBS headline intervals use the 2,998-game targets. FBS-vs-FCS comparisons against the training mean are descriptive because of the schedule-composition effect. The NumPy `matmul` RuntimeWarnings during runs are the known Apple Accelerate false alarm; every saved value is finite.
