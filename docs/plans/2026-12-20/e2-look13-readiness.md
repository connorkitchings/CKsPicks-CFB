# E2 look 13 readiness record (machinery implemented; scoring not authorized)

- **Status:** Implemented-ready 2026-12-20. Look 13 is not declared, registered or scored. The experiment ledger holds 12 looks. No headline outcome loader, `outcomes.parquet` or `pairs.parquet` was opened. Phase F, 2026 data, Production, Neon and pushes remain unauthorized.
- **Contract:** [execution contract](e2-look13-execution-contract.md) (unchanged since commit `bc8e329c`; its hash is recorded in the preflight, so its status is stated here instead of editing it).

## What was built (commit `18061470`)

| Module | Role |
|---|---|
| `scripts/research/e2_look13_scoring.py` | Pure scoring: `build_outcome_vector` (training 2018/2019/2021 plus headline 2022–2025 rows), `compute_look`, Amendment 16 record, deterministic serializers |
| `scripts/research/e2_look13.py` | Runner and CLI: `preflight`, `declare`, `score`, `report`, `verify_stages` (16 stages), ledger registration, headline and V5 loaders (refuse unless look 13 is registered) |
| `scripts/research/e2_look13_rehearsal.py` | Isolated-lab rehearsal on synthetic outcomes with the canonical write guard and 38 fault cases |

Tests: `uv run pytest tests/research/test_e2_look13*.py tests/research/test_e2_supplement*.py tests/research/test_e2_synthetic.py -q` gives 239 passed; ruff check and format are clean. No existing module was edited.

## Outcome-blind results

- **Preflight stage** `e2-look13-preflight-180614700542`, stage SHA-256 `9ff0f8dcc9c48b36799387b3b1f0f70abef18294e4bbdd9ae865f3db1b46fc29`. Run twice: identical stage hash. Receipt hashes: `power_disclosure.json` `e6e6d632…82dd`, `stage_pins.json` `fd634580…a2f`, `currency.json` `799ebecf…652`, `exposure.json` `75c49426…d8d`.
- **Rehearsal** (real pregame structure, 10,394 rows, content SHA-256 `52e58ba5…1767`; synthetic null scenario `int0-add0-D1-gaussian-eq`, replicate 1): `ok` and `all_cases_passed` are true; realized branch equals intended; the pipeline decision equals the supplement's E record on the same synthetic data; every loader call happened at 13 rehearsal looks; the first fold trains on every training row; canonical ledger still 12 looks and `conf/` listing unchanged. Receipt: `/Users/connorkitchings/cfb_ratings_lab_v6/work/e2-look13/rehearsal/receipt.json`.
- Only the null scenario was rehearsed at full scale; positive branches are covered by the toy-scale tests.

## Power disclosure (from the supplement summary stage; `power_disclosure.json`)

Prospective look 13 power, gate behavior, dispositions, interval widths and coverage use procedure E. Comparisons with the observed fits use procedure F: P(fitted ≤ 0.15675) is 45.7% at injected 0, 32.7% at 0.15, 19.2% at 0.25, 4.9% at 0.4 and 0 of 2,800 at 0.8 and 1.5; P(fitted add−blend ≥ 1.2081) is 0 at additive 0, 0.20% at 0.8, 33.9% at 1.2 (a sensitivity scenario, not an estimate). The early-week finding is diagnostic only.

## Next owner gates (nothing below has been run)

1. Review and merge this branch state into `dev` (already local; no push).
2. Declaration gate: `uv run python -m scripts.research.e2_look13 --lab-root /Users/connorkitchings/cfb_ratings_lab_v6 --work-dir /Users/connorkitchings/cfb_ratings_lab_v6/work/e2-look13 declare --authorized --preflight-stage ratings-lab/v1/runs/e2-look13-preflight-180614700542/preflight.json`, then commit `conf/research/offseason_2027/e2_look13.json`. Authorization text needed: "Authorized: declare E2 look 13."
3. Scoring gate: same command with `score --authorized`, then `report`. Authorization text needed: "Authorized: score E2 look 13." Scoring registers ledger look 13 and reads real outcomes.

## Risks to confirm before the scoring gate

- `load_headline_targets` asserts exactly 2,998 games in the 2022–2025 filter; it runs after look 13 is registered. Confirm the count with an outcome-free (`season`, `game_id`) projection first.
- Any edit to a hashed module or the pinned results document after the declaration commit invalidates the declaration; the preflight must be rerun at any new commit.
