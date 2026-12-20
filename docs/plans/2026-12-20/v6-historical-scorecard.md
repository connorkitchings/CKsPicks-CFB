# V6 historical scorecard: results

- **Status:** Executed 2026-12-20 as a descriptive readout under [protocol amendment 20](../2026-11-12/02-offseason-research-protocol.md#amendment-2026-12-20-owner-approved-amendments-19-to-21). Not a scoring run: nothing was fitted, no hypothesis or rule was added, no ledger look was appended and no disposition can change.
- **Contract:** Task 2 of the [V6 completion contract](v6-completion-contract.md#task-2-historical-scorecard-descriptive-readout-under-amendment-20).
- **Banner on every table:** exploratory: 2022–2025 development seasons, produced after look 13, not independent confirmation, no effect on any disposition. Stack margin and total MAE are derived from frozen predictions and were never registered gates.

## 1. Execution record

- **Declaration commit:** `06a10df1` (`conf/research/offseason_2027/historical_scorecard.json`): input and stage-record SHA-256s, table specification, reproduction anchors and module hashes. The code and tests are in the preceding commit `f6e54267`. The run started from the clean declaration commit.
- **Command:** `uv run python scripts/research/historical_scorecard.py --lab-root <lab-root> run`, then `report` (a full recomputation that must equal the stored bytes). Both returned the same hashes: `scorecard.json` `8ce99726…0858`, `scorecard.md` `76069a92…5fee`, `receipt.json` `0008b5fa…c86d`. A further `run` refused to overwrite.
- **Receipt:** `ratings-lab/v1/readouts/historical-scorecard-06a10df17eae/` (`scorecard.json`, `scorecard.md`, `receipt.json`), recorded in the readout register at `ratings-lab/v1/readouts/register/000001.json`. The ledger was not written: 13 looks before and after.
- **Inputs (hash-verified against the declaration and each stage record):** look 13 stage `e2-look13-scoring-ecf6be53c35c` (`predictions.parquet` columns `blend`, `add`, `v5` only; `outcomes.parquet`; `evaluation.json`), Phase D stage `phase-d-selection-70b2483344b4` (`pairs.parquet`, `outcomes.parquet`, `metrics.json`), Phase E stages `phase-e-distributions-c427fa518666` and `phase-e-finalists-c427fa518666`. Interaction, placebo and control columns are never loaded.

## 2. Reproduction anchors

All 54 checks passed before any table was written.

- Blend and V5 team forecasts agree game by game between look 13 and Phase D (maximum difference below 1e-9); outcomes are identical across look 13, Phase D and Phase E; 2,998 games; 815 games in weeks 4 and earlier.
- V5 margin 13.345 and total 13.490 and blend 9.303 / 13.096 / 12.932 (team / margin / total) reproduce, and every MAE matches its registered Phase D value to 1e-9.
- Blend-over-V5 gains and both interval types reproduce the registered Phase D comparison to 1e-9. `H_add` gain 0.0870 (registered 0.08703634680352987) and its registered interval reproduce exactly. Phase E log loss and Brier reproduce for V5, A and B.
- **V5 team-score MAE.** The contract quotes 9.586. The value is 9.58545 (9.5855 to four decimals), so 9.586 is a double rounding. By owner decision (2026-12-20) the registered Phase D `comparator_mae` is the gate for this anchor (1e-9 match, passed). The declaration carries no rounded figure for it and states this. The contract was not edited.

## 3. Tables

Values are MAE in points; "gain" is V5 MAE minus the model's MAE (positive is better); the percent is the gain over V5 MAE.

**T1 headline (2,998 games).**

| Model | Team MAE | Margin MAE | Total MAE | Team % vs V5 | Margin % vs V5 | Total % vs V5 |
|---|---|---|---|---|---|---|
| V5 | 9.5855 | 13.3449 | 13.4898 | 0 | 0 | 0 |
| F3-A | 9.3587 | 13.3037 | 12.8703 | 2.37 | 0.31 | 4.59 |
| Blend | 9.3030 | 13.0958 | 12.9324 | 2.95 | 1.87 | 4.13 |
| Stack | 9.2160 | 13.0349 | 12.8551 | 3.85 | 2.32 | 4.71 |

Stack over blend: team 0.0870 (0.94%), margin 0.0609 (0.47%), total 0.0773 (0.60%).

**T2 by season and T3 early season.** The per-season and per-week-group tables are in the receipt's `scorecard.md`. Headlines: the stack beats V5 on all three metrics in every season; the stack's margin gain over the blend is 0.010 in 2024 and its total is 0.025 worse than the blend in 2024. In weeks 4 and earlier (815 games) F3-A is worse than V5 on team (-1.59%) and margin (-4.28%); the blend is better by 1.47% (team), 1.41% (margin) and 2.43% (total); the stack by 2.60%, 2.76% and 2.66%. In later weeks (2,183 games) the stack gains 4.35% (team), 2.14% (margin) and 5.45% (total) over V5.

**T4 uncertainty (2,000 season-week blocks, seed 20260928, one shared index of 62 blocks labelled `season * 100 + week`; game-level interval is the sensitivity check).** Gain is reference MAE minus challenger MAE.

| Pair | Metric | Gain | Block 95% | Game-level 95% | Registered block 95% |
|---|---|---|---|---|---|
| Blend over V5 | team | 0.2824 | [0.213, 0.350] | [0.227, 0.338] | [0.211, 0.345] |
| Blend over V5 | margin | 0.2492 | [0.126, 0.365] | [0.142, 0.356] | [0.133, 0.361] |
| Blend over V5 | total | 0.5574 | [0.436, 0.677] | [0.446, 0.669] | [0.432, 0.678] |
| Stack over V5 | team | 0.3695 | [0.290, 0.449] | [0.302, 0.437] | none |
| Stack over V5 | margin | 0.3101 | [0.174, 0.446] | [0.195, 0.425] | none |
| Stack over V5 | total | 0.6347 | [0.468, 0.786] | [0.484, 0.786] | none |
| Stack over blend | team | 0.0870 | [0.058, 0.116] | [0.057, 0.117] | [0.058, 0.116] |
| Stack over blend | margin | 0.0609 | [0.005, 0.116] | [0.003, 0.118] | none |
| Stack over blend | total | 0.0773 | [0.014, 0.137] | [0.016, 0.139] | none |

Block conventions: the registered blend-over-V5 intervals were computed in Phase D with `season-week` string block labels (a different block ordering, so different Monte Carlo draws); the registered `H_add` interval and the shared index here use the numeric label. Both are the same method; the gains are identical and the intervals differ only by resampling noise (at most about 0.005 on an endpoint). The registered intervals are shown and were reproduced under their own convention. The new-pair intervals are descriptive, not tests.

**T5 probabilistic (Phase E registered).** V5 uses its own forecast mean and stored-sigma Gaussian; A and B use the frozen blend mean.

| Arm | Log loss | Brier | CRPS | Slope | 90% coverage |
|---|---|---|---|---|---|
| V5 | 0.5689 | 0.1943 | 9.509 | 1.022 | 0.924 |
| A | 0.5589 | 0.1904 | 9.310 | 1.158 | 0.911 |
| B | 0.5597 | 0.1907 | 9.300 | 1.137 | 0.911 |

Log loss and Brier are recomputed from the frozen win probabilities and match the registered values; slope, coverage and CRPS are the registered values. No probabilistic evaluation exists for F3-A or the stack.

**T6 plain language.** Average miss on a game's winning margin: V5 13.34 points, blend 13.10 (1.9% lower), stack 13.03 (2.3% lower). On the combined total: V5 13.49, blend 12.93 (4.1% lower), stack 12.86 (4.7% lower). These are development-season figures, produced after look 13, with no effect on any disposition.

## 4. What this does and does not establish

It reports registered predictions and outcomes already in ledger looks 11 to 13. It confirms nothing, does not change the finalist set or any disposition, and does not open the interaction. Confirmation still requires Phase F (not authorized) and promotion a separate contract.
