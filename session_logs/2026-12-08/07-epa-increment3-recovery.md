# Session: EPA Increment 3 follow-up, recovering the 138 divergent rows

## TL;DR

- **Worked On:** recovering the 138 fixture rows where cfbfastR scores EPA and the port gave null: 136 `missing_input:clock` rows (game `401331241`) and 2 `unresolved_order` rows (collision plays `-217` and `-218` of game `401310699`).
- **Outcome:**
  - Postseason clocks are recovered read-only from the raw Preview captures for all six seasons: 43,755 rows, with none still null, out of range or unparseable.
  - Parity holds on all 38 games of the 2021 postseason with zero mismatches.
  - The collision plays are resolved by state-chain evidence and match cfbfastR.
- **Plan Contract:** [`docs/plans/2026-12-08/cfbfastr-epa-pilot.md`](../../docs/plans/2026-12-08/cfbfastr-epa-pilot.md) (Amendment 4, "Increment 3 follow-up results")
- **Approval / Status:** Owner decisions of December 8, recorded as Amendment 4. The contract stays In Progress.
- **Blockers:** None
- **Next:** EPA Increment 4 (versioned play fields). It must apply `apply_recovered_clock` wherever it reads postseason plays.

**tags:** ["epa", "cfbfastr", "parity", "research", "data-quality"]

## Context and Decisions

- The work started from local `dev` at `54a05eb3`, in worktree `.worktrees/connorkitchings-epa-increment3-recovery`.
- **Root cause of the missing clocks.**
  - Postseason captures are flat CFBD records, so `clock` is a nested dict.
  - `parquet_bytes` stringifies that dict, and `normalize_plays` drops anything that is not a `Mapping`.
  - Regular-season captures survive because the whole record is wrapped in `provider_record`.
  - The raw bytes confirm this: every postseason capture stores text such as `"{'minutes': 13, 'seconds': 52}"`.
- **Decisions (Amendment 4):**
  - Recover the clocks in the EPA layer only.
  - Resolve ties only inside `build_states`. `play_order.py` and V5 lineage are untouched.
  - Defer the Silver fix as known issue 19 and a backlog item.
- **Postseason game selection.** The 2021 postseason games are chosen by their capture id. Silver `plays` has no `season_type` column, and the recovery script verifies that the capture's request was `season_type=postseason`.

## Work Completed

- **Clock recovery.** For each season, the script finds the one all-null-clock Silver capture and verifies the raw capture by SHA-256 and the manifest. It parses each clock with `ast.literal_eval`, refusing anything that is not a strict `{minutes, seconds}` literal of integers. Output is a create-once table per season at `source/clock-recovery/` in the lab root, with a receipt.
  - Every season joins one-to-one to Silver `plays`, with no unmatched rows on either side.
  - Once applied, no Silver clock is null and none conflicts.
- **Tie resolution.** `_resolve_ties` in `state.py` tries each permutation of a tie group (`play_order.tie_groups`, at most four plays), chained through the play before and the play after.
  - A permutation passes when the offense stays the same, yards-to-goal chains, and the clock does not increase within a period.
  - The group is resolved only when exactly one permutation passes.
  - Non-consecutive groups and missing values stay unresolved.
- **R references.**
  - `--postseason` mode: a create-once 2021 postseason reference (38 games, 6,532 rows) in the lab root.
  - Default mode also writes the committed recovered-clock pair for game `401331241`.
  - The four existing fixture CSVs regenerate byte for byte.
- **Tests.**
  - The three-game test now expects exactly 136 `missing_input:clock` divergences.
  - New committed recovered-clock end-to-end test (zero mismatches).
  - New local-only 2021 postseason test (38 games, zero unexplained mismatches).

## Files Modified

- `docs/plans/2026-12-08/cfbfastr-epa-pilot.md`: Amendment 4, follow-up results, status; Increment 1's 4.51% annotated as postseason-only.
- `scripts/research/epa/recover_postseason_clock.py`, `conf/research/epa/postseason_clock_recovery.json`: recovery script and pin.
- `docs/plans/2026-12-08/cfbfastr-epa-evidence/clock-recovery.{md,json}`: per-season recovery evidence.
- `src/cks_picks_cfb/epa/clock.py`, `tests/test_epa_clock.py`: clock literal parser, pinned loader, `apply_recovered_clock`.
- `src/cks_picks_cfb/epa/state.py`, `tests/test_epa_state.py`: tie resolution and its tests.
- `scripts/research/epa/prepare_cfbfastr_fixture_inputs.py`, `scripts/research/epa/generate_cfbfastr_fixtures.R`: `--postseason` mode and the recovered-clock pair.
- `tests/fixtures/epa/epa_clock_recovered_{input,expected}.csv`: new committed pair.
- `tests/test_epa_sequence.py`: updated divergence count, recovered-clock and postseason tests.
- `docs/data/known_issues.md` (issue 19), `docs/status.md` (deferred backlog), `docs/plans/index.md`, `docs/planning/v6-roadmap.md`.

## Validation

- [x] `uv run pytest tests/test_epa_model.py tests/test_epa_state.py tests/test_epa_sequence.py tests/test_epa_clock.py -q`: 143 passed, 2 skipped (the local-only tests)
- [x] `CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6 uv run pytest tests/test_epa_sequence.py -k "week5 or postseason"`: 2 passed
- [x] Default-mode R regeneration: the four existing CSVs and the new pair are byte-identical across runs; the `--postseason` rerun refuses to overwrite
- [x] `make check`: the Python half in the worktree (2,944 passed, 29 skipped) and the web half in the main checkout (`web/` unchanged; lint, typecheck, publication 531 of 532 passed with 1 skipped and 0 failed, build, noon-dispatch 14 of 14)
- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`

## Amendments and Blockers

- Amendment 4 (owner, December 8). No stop gate was hit.

## Handoff Notes

- **Resume at:** EPA Increment 4.
- **Watch out for:**
  - The 2021 postseason games have `week == 1`, so a week-1 selection would mix them in, with null Silver clocks unless the recovered clocks are applied.
  - The clock-recovery receipts record commit `24a37a07` with `tree_clean: false`, because the script ran before its own commit. The receipts pin the script and `clock.py` by SHA-256.
  - Check the 2026 postseason capture path before EPA Increment 9.
