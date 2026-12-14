# Session: EPA Increment 3, state normalization and sequence EPA

## TL;DR

- **Worked On:** EPA Increment 3. Pure-Python state normalization (`build_states`) and sequence EPA (`sequence_epa`, with the field-goal model) ported from cfbfastR `cd679d31`, plus a local week-5 R reference.
- **Outcome:** Parity with cfbfastR's own engine holds within 2e-15 on the three committed games and on all 61 games of 2021 week 5, with zero unexplained mismatches. The documented divergences are the missing-clock rows (136 in the fixtures) and the two collision plays quarantined by `unresolved_order`.
- **Plan Contract:** [`docs/plans/2026-12-08/cfbfastr-epa-pilot.md`](../../docs/plans/2026-12-08/cfbfastr-epa-pilot.md) (Amendment 3, "Increment 3 results")
- **Approval / Status:** Owner decisions of December 8, recorded as Amendment 3. The contract stays In Progress, with Increments 1–3 complete.
- **Blockers:** None
- **Next:** EPA Increment 4, the `byplay_epa_v1` contract and `src/cks_picks_cfb/epa/fields.py`, in a fresh session with `.agent/skills/implement-plan/`.

**tags:** ["epa", "cfbfastr", "parity", "research"]

## Context and Decisions

- The work started from local `dev` at `5c1668b3`, after Increment 2, in worktree `.worktrees/connorkitchings-epa-increment3-state`.
- Amendment 3 records three owner decisions:
  - Field-goal and extra-point attempts use the make/miss mixture with the pinned `fg_model.ubj`.
  - A missing clock gives null EPA with reason `missing_input:clock`, and those rows are a documented parity divergence.
  - The engine is fed only `byplay_v2` rows joined to Silver `plays`.
- The amendment's field-goal wording was corrected to match R. Only the missed-kick state is zeroed when its clock is 0 or less, so FG then equals the make probability (`R/pbp_create_epa.R:459-464`).
- cfbfastR behaviours that contradict a contract rule were recorded as divergences, not copied. The full list is in the contract's results section.

## Work Completed

- **`build_states`** ports the stages from play ordering through `.pbp_prep_epa_df_after`.
  - Every state, flag and `play_type` column equals the R output exactly, except `new_TimeSecsRem` in the null-clock game, where R writes 0.
- **`sequence_epa` and `FGModel`** port `.pbp_create_epa` and `.pbp_epa_fg_probs`.
  - No null state reaches a booster.
  - `FGModel` is pinned by SHA-256 like `EPModel`.
- **Week-5 reference.** A `--week` mode in both fixture scripts wrote a create-once reference to `$CFB_LAB_LOCAL_ROOT/output/epa-r-reference/2021-week5/`: 61 games, 10,415 rows, with a `receipt.json`.
- **Integration fixes found on week 5:**
  - An incomplete after state no longer quarantines a play at state level. Three touchdowns with a null `new_distance` have a fixed EP after; `sequence_epa` assigns after-state reasons only when EPA is actually null.
  - A missing `play_text` is now reported as `missing_input:play_text` rather than `missing_input:play_type`.
- **PPA missingness among eligible 2021 scrimmage plays:** 270 of 110,979 (0.24%).

## Files Modified

- `docs/plans/2026-12-08/cfbfastr-epa-pilot.md`: Amendment 3, Increment 3 results and status.
- `docs/plans/index.md`, `docs/planning/v6-roadmap.md`: Increment 3 complete; next is Increment 4.
- `src/cks_picks_cfb/epa/state.py`, `tests/test_epa_state.py`: new.
- `src/cks_picks_cfb/epa/sequence.py`, `tests/test_epa_sequence.py`: new, including the end-to-end tests and the local week-5 test.
- `src/cks_picks_cfb/epa/model.py`, `src/cks_picks_cfb/epa/__init__.py`, `tests/test_epa_model.py`: `FGModel`.
- `scripts/research/epa/generate_cfbfastr_fixtures.R`, `scripts/research/epa/prepare_cfbfastr_fixture_inputs.py`: the `--week` mode.

## Validation

- [x] `uv run pytest tests/test_epa_model.py tests/test_epa_state.py tests/test_epa_sequence.py -q`: 114 passed with `CFB_LAB_LOCAL_ROOT` set; without it the week-5 test skips.
- [x] Week-5 parity: zero unexplained mismatches.
- [x] Default-mode R regeneration: the four committed CSVs are byte-identical, and only the `session_info.txt` timestamp moves (restored).
- [x] `make check`. The Python half ran in the worktree: 2,914 passed, 28 skipped, and strict docs built. The web half ran in the main checkout, because the worktree has no `web/node_modules` and the branch changes no web, ops or contract files.
- [x] `git diff --check`

## Amendments and Blockers

- Amendment 3 (owner decisions; field-goal wording aligned with R). No stop gate.

## Handoff Notes

- **Resume at:** EPA Increment 4.
- **Watch out for:**
  - The owner should confirm the `unresolved_order` quarantine of collision plays `-217`/`-218` (R scores both).
  - Rejection of a partly missing clock is tested only on synthetic games.
  - The timeout and period-marker look-ahead branches are unexercised because those rows are not fed.
  - Nothing is pushed: local `dev` is ahead of `origin/dev` until the owner's push instruction after the December 13 close.
