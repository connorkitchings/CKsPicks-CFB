# Session: Implement V6 research foundation

## TL;DR

- **Worked On:** Scoring module, hash-chained ledger, `forecast_parent_v1` validator, overtime/regulation-margin facts builder and FBS/FCS crosswalk builder.
- **Outcome:** All five foundations implemented and tested; both builders ran twice against the Preview lake with identical stage hashes; probe parity reproduced.
- **Plan Contract:** [`docs/plans/2026-11-29/v6-research-foundation.md`](../../docs/plans/2026-11-29/v6-research-foundation.md)
- **Approval / Status:** Owner-approved 2026-11-29; now `Implemented` with mechanical amendments recorded in the contract.
- **Blockers:** None. `plays_missing_overtime` quarantines (see Work Completed) are a finding for Sol, not a stop gate.
- **Next:** Sol reviews the overtime quarantine counts; push `dev` only after it is reconciled with `origin/dev` and no weekly run is in progress.

**tags:** ["v6", "research-foundation", "scoring", "ledger", "forecast-parent", "overtime", "classification"]

## Context and Decisions

- Local `dev` was at `5467f369`, not pushed. Work was done in a worktree branched from `dev` and merged back with `--no-ff`.
- Probe baseline: `scripts/research/run_probabilistic_probes.py` SHA-256 `8994da1c5b873864541f558cb259b1399c82a674c1e7b5b2cbe9d981a679c302` (pinned in the parity test; the file is unchanged).
- Mechanical interpretations are listed as amendments in the contract.

## Work Completed

- **Scoring** (`ratings_lab/scoring.py`): 35 fixture tests. Parity test (4 tests, not skipped) reproduces P1 and P6 at `abs_tol=1e-12`, recalibration within 1e-6, corrected MDE `recorded × 2264/2998` for all eight P6 metrics, and rounded P6(b) 0.0017 / 0.0006 / 0.0167.
- **Ledger** (`ratings_lab/ledger.py`): 40 tests on local and fake-R2 stores.
- **Forecast parent** (`ratings_lab/forecast_parent.py`): 19 tests covering every listed defect.
- **Overtime facts** (`build_overtime_facts.py`): run twice, identical output. Identity `9fc64991575e8024`, stage SHA-256 `60d0947e00f4a98da4c247429150b87059327926ab21a6b5bbf26225c0ff23cd`, facts SHA-256 `118b58f357010be5bebff60b5e029d3b4a8f343b6750981d8580ce9d99837e6a`.
- **Classification** (`build_classification_crosswalk.py`): run twice, identical output. Identity `28b3be0320d512ca`, stage SHA-256 `499369b80e679f5eb3877d9f425950e8570a40b0de8b4fab6078d9654ed558b2`, game population SHA-256 `6ec3c3ec53611f45e04fa822785297dc48f3ca656f6508800a8a401c2addeba8`, teams SHA-256 `466484983a98aea7c89b5f700768cf7cc9b46c668fedd2aa464c954a7db39db8`.

### Per-season overtime facts (games / overtime / quarantined)

| Season | Games | Overtime | Quarantined | Reasons |
|---|---|---|---|---|
| 2015 | 829 | 34 | 2 | `overtime_without_tied_regulation` 1, `plays_exceed_line_scores` 1 |
| 2016 | 832 | 40 | 1 | `line_score_period_count_invalid` 1 |
| 2017 | 834 | 31 | 1 | `line_score_period_count_invalid` 1 |
| 2018 | 845 | 32 | 3 | `line_score_sum_mismatch` 1, `overtime_without_tied_regulation` 1, `plays_missing_overtime` 1 |
| 2019 | 848 | 30 | 0 | none |
| 2021 | 849 | 31 | 4 | `plays_missing_overtime` 4 |
| 2022 | 854 | 40 | 6 | `plays_missing_overtime` 6 |
| 2023 | 868 | 33 | 5 | `plays_missing_overtime` 5 |
| 2024 | 873 | 35 | 1 | `line_score_period_count_invalid` 1 |
| 2025 | 888 | 43 | 1 | `plays_missing_overtime` 1 |

Cross-check against the P5 report (plays-based overtime): 2022 854/34, 2023 868/28, 2024 873/35, 2025 888/42. Line-score overtime exceeds P5 by 6, 5, 0 and 1, which equals the `plays_missing_overtime` quarantine count in each season. Those are games whose line scores show overtime but whose plays stop at period 4; the contract's rule quarantines them. Evidence: `line_scores+plays` for every game from 2021 on; 2015–2019 have 7, 16, 5, 3 and 1 `line_scores_only` games.

### Game population (fbs_fbs / fbs_fcs; no quarantines in any season)

| Season | Games | `fbs_fbs` | `fbs_fcs` |
|---|---|---|---|
| 2015 | 829 | 724 | 105 |
| 2016 | 832 | 719 | 113 |
| 2017 | 834 | 736 | 98 |
| 2018 | 845 | 733 | 112 |
| 2019 | 848 | 734 | 114 |
| 2021 | 849 | 732 | 117 |
| 2022 | 854 | 734 | 120 |
| 2023 | 868 | 750 | 118 |
| 2024 | 873 | 752 | 121 |
| 2025 | 888 | 762 | 126 |

Crosswalk: 6,789 team-season rows; FBS teams per season 128, 128, 130, 130, 130, 130, 131, 133, 134, 136 (2015–2019, 2021–2025).

## Files Modified

- `src/cks_picks_cfb/ratings_lab/{scoring,ledger,forecast_parent,game_facts}.py` and `__init__.py` (module imports)
- `scripts/research/build_overtime_facts.py`, `scripts/research/build_classification_crosswalk.py`
- `tests/ratings_lab/test_{scoring,scoring_probe_parity,ledger,forecast_parent,game_facts,classification}.py`
- `docs/plans/2026-11-29/v6-research-foundation.md` (status, amendments)
- Lab outputs under `~/cfb_ratings_lab_v6/output/ratings-lab/v1/` (`v6-foundation/`, `runs/`)

## Validation

- [x] `PYTHONPATH=src:. uv run pytest tests/ratings_lab -q`: 216 passed, 3 skipped without the lab root
- [x] Parity test with `CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6`: 4 passed, none skipped
- [x] `run_probabilistic_probes.py --check`: MAE 13.3449 over 2,998 games; `git diff --stat dev` of the probe is empty
- [x] Both builders twice: identical stdout and stage hashes
- [x] `make check`: ruff, contracts, 2690 pytest passed / 27 skipped, and `mkdocs --strict` pass. The `web` lint step fails in the worktree only because `web/node_modules` is absent; `npm --prefix web run lint` passes in the main checkout and the diff touches no `web/` file.
- [x] `git diff --check`; `git diff --name-only dev` lists only Scope paths

## Amendments and Blockers

- Mechanical amendments only; see the contract. No stop gate triggered.

## Handoff Notes

- **Resume at:** Session complete. Sol to review the `plays_missing_overtime` quarantines (17 games across 2018, 2021–2023 and 2025) before F5/G1 consume the facts table.
- **Watch out for:** `dev` is ahead 15 and behind 1 against `origin/dev`; reconcile before pushing and do not push during a weekly run. Ledger `protocol_hash` is checked at append only.
