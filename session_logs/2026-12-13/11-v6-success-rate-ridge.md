# V6 Increment 4: success-rate ridge implementation

## TL;DR

- **Worked On:** the approved success-rate ridge contract, from runner to the one scoring look and its checkpoint.
- **Outcome:** **advance**, exploratory. Team-score MAE gain +0.0568 (block 95% +0.016 to +0.097) against δ = 0.05; control −0.003. Ledger look 6. Nothing adopted.
- **Plan Contract:** [`docs/plans/2026-12-13/success-rate-ridge-comparison.md`](../../docs/plans/2026-12-13/success-rate-ridge-comparison.md)
- **Approval / Status:** owner approval 2026-12-13 (log 10); Implemented.
- **Blockers:** None.
- **Next:** draft the Increment 5 selection contract. Holdout export and F3 preflight remain unapproved. `dev` is not pushed.

**tags:** ["v6", "research", "ratings-lab"]

## Context and Decisions

- Preflight ran at `4a61a290`; declaration `ff40b1ab`; run `success-rate-ridge-ff40b1ab17d0`.
- The declaration pins four modules (the runner and its three research imports) and 37 inputs.
- Before scoring, season-to-date success rates on 2022–2025 were compared with 2015–2021 (inputs only), because the newer play data had not passed through Increment 3.
- Added a `declare` command that writes the config from the preflight stage, so no hash is typed by hand.
- `report` works only with the declaration commit checked out, because the ledger entry's commit must equal HEAD.

## Work Completed

- Runner, weekly assembly and tests; read-only Preview mirror of 2022–2025 `byplay`.
- Preflight: parity exact on 3,080 checkpoint rows, R0 replay difference 0.0, identical stage hash on rerun.
- One scoring look, reproduced by `report`; contract Results, roadmap, exposure table and plan index.

## Files Modified

- `scripts/research/success_rate_ridge.py`: runner.
- `tests/ratings_lab/test_success_rate_ridge.py`: synthetic tests.
- `conf/research/offseason_2027/success_rate_ridge.json`: declaration.
- `docs/plans/2026-12-13/success-rate-ridge-comparison.md`, `docs/plans/index.md`, `docs/planning/v6-roadmap.md`.

## Validation

- [x] `make check` (3,497 passed, 19 skipped; web checks passed)
- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`
- [x] `repeatable_signals.py` still `6cccd7bf…`; ledger holds exactly one `v6_success_rate_ridge` look

## Amendments and Blockers

- None.

## Handoff Notes

- **Resume at:** Session complete.
- **Watch out for:** the gain fades by season (2024 and 2025 below δ) and the predicted games-played pattern did not appear; Increment 5 should weigh both.
