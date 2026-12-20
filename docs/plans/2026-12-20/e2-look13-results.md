# E2 look 13 results (scored 2026-12-20)

- **Status:** Scored once under the owner's authorization "Authorized: score E2 look 13." (2026-12-20). `report` reproduced the result in memory with `reproduced: true` and the same stage hash. Results below are stated as the frozen [execution contract](e2-look13-execution-contract.md) decides them, with no reinterpretation.
- **Run:** `e2-look13-scoring-ecf6be53c35c`, commit `ecf6be53c35cd2d48f5fe2c308a031675eac364e` (the declaration commit, which touches only `conf/research/offseason_2027/e2_look13.json`). Headline population: 2,998 FBS-vs-FBS regular-season games, 2022–2025.
- **Phase F, 2026 data, Production, Neon, V5 bundles and pushes are not authorized and were not touched.** Any action this result implies needs a separate owner decision.

## Decision (`decision.json`)

| Field | Value |
|---|---|
| `status` | `ok` |
| `disposition` | Close: a practically meaningful interaction is ruled out this cycle |
| `additive_label` | supported above delta |
| `record` | additive-only improvement; no interaction claim |
| `S_int` | false |
| `S_add` | true |
| `U` | true |
| `classes` | `H_add` Above, `H_int` Below, `U` Above |
| `integrity_failures` | none |

Per the contract's interpretation rule, "Below" for `H_int` means insufficient evidence for a practically meaningful (at least δ = 0.03) interaction gain under this layer and these inputs. It is not evidence that matchup effects do not exist.

## Comparisons (`evaluation.json`)

| Comparison | Gain | Lower bound L | Upper bound R | p | Stability |
|---|---|---|---|---|---|
| `H_add` | 0.0870 | 0.0576 | 0.1161 | 0.0010 | true |
| `H_int` | −0.0004 | −0.0047 | 0.0036 | 1.0 | false |
| `U` | 0.0866 | 0.0570 | 0.1155 | 0.0010 | true |
| `add_placebo` | 0.0889 | 0.0592 | 0.1180 | 0.0010 | n/a |
| `int_placebo` | 0.0006 | −0.0037 | 0.0047 | 0.7626 | n/a |

Holm-adjusted p: `H_add` 0.0020, `H_int` 1.0. `S_add` conditions (Holm, lower bound, placebo, stability) are all true; `S_int` conditions are all false.

## By season and early weeks

Fitted RMS by season (2022 / 2023 / 2024 / 2025 / pooled):

- `add_blend`: 1.194 / 1.170 / 1.302 / 1.149 / 1.205
- `int_add`: 0.165 / 0.168 / 0.190 / 0.151 / 0.169
- Early-week share of fitted movement: `add_blend` 0.152, `int_add` 0.113.

Stability detail (minimum seasonal gain; early-week gain, weeks up to 4):

| Comparison | Target | Min season gain | Seasonal | Early gain | Early |
|---|---|---|---|---|---|
| `H_add` | team | 0.0430 | true | 0.1119 | true |
| `H_add` | margin | 0.0097 | true | 0.1965 | true |
| `H_add` | total | −0.0247 | true | 0.0299 | true |
| `H_int` | team | −0.0053 | true | −0.0024 | false |
| `H_int` | margin | −0.0045 | true | −0.0093 | false |
| `H_int` | total | −0.0042 | true | 0.0048 | true |

Expanding-window folds (training rows): 2022 4,398; 2023 5,866; 2024 7,366; 2025 8,870. Training-column means are at most 2.6e-15 in absolute value.

## SPA and MCS (reported only)

- SPA: statistic 5.699; p-values lower, consistent and upper all 0.0. Mean gain `add` 0.0870 (t 5.70), `int` 0.0866 (t 5.70).
- MCS included: `add` (p 1.0), `int` (p 0.8395). Eliminated: `v5` (p 0.0), `blend` (p 0.0).

## Amendment 16 record (reported only)

Reference arm `v5`, status `ok`. `add_plc` and `int_plc` each clear in 20 of 20 fits; aggregate `clears` is true for both. Aggregate `add_plc` gain: team 0.281, margin 0.249, total 0.554. Aggregate `int_plc` gain: team 0.368, margin 0.308, total 0.633.

## Hashes

Scoring stage key `ratings-lab/v1/runs/e2-look13-scoring-ecf6be53c35c/scoring.json`, SHA-256 `a9c921b3e126b4f8b7c67ed4f6b47db08f82043fda51c686e01769760f4c7466`. Runtime receipt `runtime.json` SHA-256 `331dc12a980b885a05e00313929eef099ad2c5d8b04858913153f676ab9b4d0a`.

| Output | SHA-256 |
|---|---|
| `predictions.parquet` | `91ddb950b0957ccf2aa15e1bca30192188bb837c049e56c4f67d9c7dfb1d60ad` |
| `outcomes.parquet` | `7d742c2b83b9873685d383c7889f1f58ee448d2f436dc2c536ca245c0ff4b34f` |
| `evaluation.json` | `8fd9f115fb8a5d6e9519811efa9fd08b78140ff65c1ace04fa7283035dabe0e7` |
| `folds.json` | `8ff1edff07b486afc8ac6c299b42b05142a9b1155f5a80f6b46a5a19f7a678fc` |
| `amendment16.json` | `5deb1798fbc3e1f2743738edd1816e5f51fdc2c620183e2b30eab976c52412e7` |
| `spa_mcs.json` | `fac12c5aadc989892dc5bbe91421e67990f72c7972142855997b33eaf49f2952` |
| `decision.json` | `bbada26f92d91e45c0de3319ffc823ef73e8fac7fe7c4bcf5894e73a317d758c` |

## Ledger state

The experiment ledger holds 13 looks. Look 13 (`000013.json`) is the only entry in family `v6_e2_matchup_interaction`, arm `e2_matchup_interaction`, `run_id` `e2-look13-scoring-ecf6be53c35c`, commit `ecf6be53c35c`. A second scoring is refused.

## Reproducing

`report` reproduces only from a checkout of `ecf6be53`, because the `run_id` and the registered commit derive from HEAD. This results commit, made after `report`, does not reproduce from `dev` HEAD; check out `ecf6be53` and run `report` with the same `--lab-root` and `--work-dir` flags.
