# Session: EPA Increment 2, model pinning, Python adapter and R fixtures

## TL;DR

- **Worked On:** Pinning the cfbfastR expected-points model, a pure-Python adapter, and R reference fixtures.
- **Outcome:** Increment 2 is complete with no stop gate. The 2004–2025 cfbfastR EP booster and its field-goal companion are pinned by SHA-256 and committed with attribution. The adapter matches pinned R cfbfastR on 979 states to 1.1e-16 (probabilities) and 8.9e-16 (EP). Three full 2021 game sequences are committed for Increment 3.
- **Plan Contract:** [cfbfastR EPA pilot](../../docs/plans/2026-12-08/cfbfastr-epa-pilot.md#increment-2-results)
- **Approval / Status:** Owner-approved session decisions: declare `xgboost==3.1.1`, install R with Homebrew, one-time pinning downloads. Owner choices during the session (Amendment 2): pin the 2004–2025 booster instead of the live 2004–2026 retrain, and install cfbfastR from GitHub commit `cd679d31`. The contract stays In Progress.
- **Blockers:** None.
- **Next:** EPA Increment 3 (state normalization), in its own session. Decide the field-goal treatment and the missing-clock parity rule there.

**tags:** ["research", "epa", "model", "data"]

## Context and Decisions

- On December 1 the `cfb_model_artifacts` release and sportsdataverse-py replaced the EP booster with one trained over 2004–2026 (2,336,419 rows), in-sample on the 2026 holdout season. The owner chose the previous booster (trained 2026-08-02, 2004–2025, 2,219,971 rows), taken from sportsdataverse-py commit `05bfcb16`. Release assets are replaced in place, so the pin cites git history.
- XGBoost EP scoring is only on cfbfastR GitHub `main` (DESCRIPTION 3.1.0). CRAN 3.0.0 still uses the retired `nnet` model, so the R reference was built from commit `cd679d31`.
- The 9.0 MiB booster is committed. It is under the contract's 10 MiB limit and redistribution is permitted: MIT for sportsdataverse-py, which packages the file, and CC-BY-4.0 for the release repository. The 1,000 KB pre-commit size check exempts `src/cks_picks_cfb/epa/models/*.ubj`.

## Work Completed

- `8ce94578` declares `xgboost==3.1.1` in `pyproject.toml` and `uv.lock`.
- `0621baee` adds the pin (`conf/research/epa/cfbfastr_ep_model.json`), the boosters, cards, `NOTICE.md` and the MIT text, plus the adapter (`src/cks_picks_cfb/epa/`) and `tests/test_epa_model.py`.
- `126e477d` adds `scripts/research/epa/prepare_cfbfastr_fixture_inputs.py`, `generate_cfbfastr_fixtures.R` and the fixtures in `tests/fixtures/epa/`. Generation ran offline behind a dead proxy, made no CFBD calls, and reproduces every CSV byte for byte.
- The docs commit records the Increment 2 results and Amendment 2 in the contract, the roadmap and the plans index.
- Outside the repository: R 4.6.2 (Homebrew), the cfbfastR library at `$CFB_LAB_LOCAL_ROOT/r-lib/cfbfastr-cd679d31`, and the booster mirrors at `$CFB_LAB_LOCAL_ROOT/source/cfbfastr-models/`.

## Files Modified

- `pyproject.toml`, `uv.lock`, `.pre-commit-config.yaml`
- `conf/research/epa/cfbfastr_ep_model.json`; `src/cks_picks_cfb/epa/` (adapter and `models/`); `tests/test_epa_model.py`
- `scripts/research/epa/generate_cfbfastr_fixtures.R`, `scripts/research/epa/prepare_cfbfastr_fixture_inputs.py`, `tests/fixtures/epa/`
- `docs/plans/2026-12-08/cfbfastr-epa-pilot.md`, `docs/planning/v6-roadmap.md`, `docs/plans/index.md`

## Validation

- [x] `uv run pytest tests/test_epa_model.py -q`: 16 passed (parity, checksum mismatch, missing feature, invalid down, blocked network, lab-root fallback).
- [x] `make check`: the Python half ran in the worktree (ruff, contracts, quality, 2,817 tests passed, 27 skipped, strict MkDocs). The worktree has no `web/node_modules`, so the web half ran in the main checkout (lint, typecheck, 531 publication tests, build, 14 noon-dispatch tests). This branch makes no changes in `web/` or `ops/`.
- [x] `uv sync --frozen` keeps xgboost 3.1.1.
- [x] `uv run mkdocs build --strict` and `git diff --check` passed.

## Amendments and Blockers

Amendment 2 is recorded in the contract. Nothing was written to any lake, release, Neon or `contracts/`. Nothing was pushed.

## Handoff Notes

- **Resume at:** EPA Increment 3, state normalization.
- **Watch out for:**
  - All 38 null-clock 2021 games are null on every row. cfbfastR scores those states anyway, using xgboost's missing-value branch; the adapter refuses them.
  - The sequence fixtures feed only `byplay_v2` rows, not the timeout and end-of-period rows that cfbfastR's look-ahead logic would read.
  - The field-goal make/miss treatment is a material choice reserved for Increment 3.
  - On Linux x86_64, xgboost pulls `nvidia-nccl-cu12` (about 336 MB) into CI installs.
