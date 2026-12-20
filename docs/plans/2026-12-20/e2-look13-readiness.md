# E2 look 13 readiness record (machinery implemented; scoring not authorized)

- **Status:** Declared at `ecf6be53` (2026-12-20) and scored once; `report` reproduced it and the experiment ledger holds 13 looks. See the [results](e2-look13-results.md). The text below records the pre-declaration state. Phase F, 2026 data, Production, Neon and pushes remain unauthorized.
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

## Implementation note: headline loader (2026-12-20)

An outcome-free check found that `load_headline_targets` filtered the feature frame by season only. The 2022–2025 frame holds 3,659 games (3,483 regular season plus 176 postseason; the 3,483 are 2,998 FBS–FBS and 485 FBS–FCS), so the 2,998-game assertion would have failed after look 13 was registered, spending the look with no result. This was an implementation defect, not a scientific change. Fixed in `d6717bab` (merged at `0f221b61`), touching only `e2_look13.py`, `e2_look13_rehearsal.py` and `test_e2_look13.py`:

- `headline_game_keys(root)` derives the (`season`, `game_id`) keys outcome-free, mirroring the schedule population rule (drop the postseason list, inner-join the pinned population one-to-one, keep both sides `fbs`), and asserts `game_id` is unique across the headline seasons and that exactly 2,998 games remain.
- `load_headline_targets` reads points only after a season and `game_id` row filter, then confirms membership by an exact composite join and set equality.
- Preflight now compares the derived keys with the structure's 2022–2025 keys and records `headline_games` (2,998) and `headline_keys_sha256` in `inputs.json`. A new injected `headline_keys_loader` lets the rehearsal run the same check using a structure-derived equivalent.
- Tests: 243 pass, including a regression test that runs the real loaders on synthetic Parquet fixtures (postseason, FBS–FCS, duplicated `game_id`, a key matching on `game_id` but not `season`). The execution contract and results document are untouched, and the 16 completed stages do not hash the changed modules.

**Validation after the fix (outcome-free).** The preflight at `0f221b61` (stage `e2-look13-preflight-0f221b616ae6`, stage SHA-256 `575d5416ca85…`) ran twice with an identical stage hash; `inputs.json` reports 2,998 headline games, keys SHA-256 `dcebc0fb…9c2d`, equal to the structure's keys. The full-scale null rehearsal was rerun: `ok` and `all_cases_passed` are true across 38 cases, the canonical ledger still holds 12 looks and the `conf/` listing is unchanged. The stage named in the old declare command (`…180614700542…`) is superseded; the declaration preflight is rerun on the final clean commit and its key and hash are given at the gate.

## Pre-declaration review (statistical judgment, 2026-12-20)

Look 13 stays justified, but chiefly for `H_add`, not `H_int`.

- **`H_int`** is close to pre-determined. The fitted `int − add` RMS of 0.157 is typical of true RMS 0–0.25 (probability 46% at 0, 19% at 0.25 under procedure F) and rare at 0.4 (4.9%). Under the expanding-window procedure E, a true RMS ≤ 0.4 gives "Below δ" in at least 99% of datasets. "Below δ" would mean insufficient evidence for a practically meaningful (≥ δ) interaction gain under this layer and these inputs. It is not evidence that matchup effects do not exist.
- **`H_add`** has real power. With true additive 0, a fitted `add − blend` RMS ≥ 1.21 occurred in 0 of 13,500 synthetic datasets, so the training seasons show additive structure the null does not produce. At true 1.2, `S_add` is 56% and L > δ is 23.5%; the early-week stability gate is the main one that fails. Caveats: the additive input `V_D` is thin (reliability lower bound 0.043) and forecast movement is not accuracy.
- Dropping `H_int` or relaxing the early-week gate would change the frozen specification without new evidence, and Amendment 2 allots the look only to E2, so declining saves nothing for Phase F. Recommendation: proceed with both hypotheses, unchanged specification, thresholds, Holm family and single-look allocation.

## Next owner gates (nothing below has been run)

1. Done. Review and merge this branch state into `dev` (already local; no push).
2. Done (declared at `ecf6be53`). Declaration gate: `uv run python -m scripts.research.e2_look13 --lab-root /Users/connorkitchings/cfb_ratings_lab_v6 --work-dir /Users/connorkitchings/cfb_ratings_lab_v6/work/e2-look13 declare --authorized --preflight-stage <key from the declaration preflight at the final clean HEAD>`, then commit `conf/research/offseason_2027/e2_look13.json`. Authorization text needed: "Authorized: declare E2 look 13."
3. Done (scored and reproduced; see results). Scoring gate: same command with `score --authorized`, then `report`. Authorization text needed: "Authorized: score E2 look 13." Scoring registers ledger look 13 and reads real outcomes.

## Risks to confirm before the scoring gate

- Resolved: the headline count is now an outcome-free preflight gate (see the implementation note above).
- Any edit to a hashed module or the pinned results document after the declaration commit invalidates the declaration; the preflight must be rerun at any new commit.
