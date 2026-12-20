# Session: V6 Task 5a frozen fits, forecast machinery and synthetic rehearsal

## TL;DR

- **Worked On:** Phase F frozen fits (stack layer, F3-A correction, blend rule, B scale) through 2025, the forecast and one-time scoring machinery, and a synthetic rehearsal.
- **Outcome:** Fits written once and hashed (manifest `68867e9c379cd601be29e371979864bf79b7b646bb0b19ccd50e796c1e6a216e`), recomputed identically a second time; machinery and rehearsal pass behavior tests. No 2026 data touched; ledger still 13.
- **Plan Contract:** [`docs/plans/2026-12-20/v6-path-to-confirmation.md`](../../docs/plans/2026-12-20/v6-path-to-confirmation.md)
- **Approval / Status:** Task 5a authorized by the owner on 2026-12-20; Task 5b not authorized.
- **Blockers:** None for 5a. 5b needs amendment 22 and the verified-week set.
- **Next:** Orchestrator merges into local `dev`; 5b builds outcome-blind 2026 forecasts.

**tags:** ["v6", "phase-f", "frozen-fits"]

## Context and Decisions

- Reused registered code unchanged: `e2_layer.fit_fold` (stack), `phase_d_selection.fit_fold` (F3-A), `predictive_distributions.fit_scale_model` (B). `phase_d_selection.fit_fold` refuses season 2026 by design; the fit is selected only by explicit training seasons, so the season argument is 2027 and every input frame is refused if it holds a season after 2025.
- Stack outcomes come from the hash-pinned look 13 `outcomes.parquet` (2022-2025) and the training-season targets; no 2026 value exists in either.
- Anchors (all zero gap) gate the freeze: stack vs look 13 2025 `add`, B vs Phase E 2025 scale, F3-A vs look 8 (2022, bitwise) and Phase D 2025, blend rule vs Phase D.
- The F3-A input assembly reads play data and takes about nine minutes per run.

## Work Completed

- Frozen-fit hashes: stack `09be626020ef5e31f5d1c9cc4956212c6883eaf820e7d0479622dbd7b173f19d`, F3-A `680b6783df6df091eb01946737753f49ea05cf18f07236c77570c27a587cca53`, blend `4184c309b1a4c114b73e0f9cdcd36c316cfe038087fa89b942a25634b99b21b1`, B `308e39fd3ecbd55fe4981a9009c39e7b292088e99b061323678a34c1070d2893`. B: b0 2.7522, b1 0.2849, b2 0.
- Machinery with an injected environment; the real outcome loader refuses; repeat scoring, wrong authorization and declaration drift refused; a crash after the outcome loader still blocks a rerun.

## Files Modified

- `scripts/research/phase_f_fits.py`, `phase_f_anchors.py`, `phase_f_machinery.py`, `phase_f_rehearsal.py` and `tests/research/test_phase_f_machinery.py` (new)
- `docs/plans/2026-12-20/v6-path-to-confirmation.md` (5a results entry)

## Validation

- [x] `tests/research/test_phase_f_machinery.py` (20 tests)
- [x] `freeze` then `verify` on the real lab: identical hashes
- [x] Ledger directory holds 13 files
- [x] `make check` Python stages: ruff, contracts, quality registry, pytest (4,871 passed, 39 skipped), mkdocs strict. The web lint stage stops with `eslint: command not found` because this worktree has no `web/node_modules` (`make web-install` not run); no web file changed.
- [x] `git diff --check`, `uv run mkdocs build --strict`

## Amendments and Blockers

- None. Open readings of amendment 19 are listed in the contract's 5a results entry.

## Handoff Notes

- **Resume at:** Task 5b after amendment 22.
- **Watch out for:** the freeze directory refuses overwrite; a code change after the freeze changes module hashes, so 5b must cite manifest `68867e9c...`.
