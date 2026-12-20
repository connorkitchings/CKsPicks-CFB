# Session — E2 look 13 headline loader fix

## TL;DR

An outcome-free count showed the headline-outcome loader would have raised after look 13 was registered, spending the look with no result. The loader now derives its game keys outcome-free and preflight checks them. The work is revalidated and stopped at the declaration gate.

**tags:** ["research", "e2", "fix"]

## Context and Decisions

The loader filtered by season only (3,659 games) but asserted 2,998. This was an implementation defect, not a scientific change. Every filter uses the composite (`season`, `game_id`) key; the `game_id` prefilter is used only after asserting `game_id` is unique across 2022–2025. Specification, thresholds, Holm family and the single-look allocation are unchanged. The statistical review is recorded in the [readiness record](../../docs/plans/2026-12-20/e2-look13-readiness.md): proceed with both hypotheses, with `H_add` as the real test and `H_int` expected to close as "Below δ".

## Work Completed

- Fix `d6717bab`, merged at `0f221b61`: `headline_game_keys`, a safer `load_headline_targets`, a preflight key check, an injected `headline_keys_loader`, and rehearsal wiring.
- Validation preflight at `0f221b61`: stage `e2-look13-preflight-0f221b616ae6`, SHA-256 `575d5416ca…` run twice, identical. `inputs.json` reports 2,998 games, equal to the structure's keys.
- Full-scale null rehearsal rerun: 38 cases pass, ledger still 12 looks, `conf/` unchanged.

## Files Modified

`scripts/research/e2_look13.py`, `scripts/research/e2_look13_rehearsal.py`, `tests/research/test_e2_look13.py`, the readiness record, `docs/plans/index.md`, this log.

## Validation

- [x] 243 tests pass; `ruff check` and `ruff format --check` are clean.
- [ ] `make check` stopped at `npm --prefix web run lint` (`eslint: command not found`; `web/` dependencies are not installed in the worktree). Nothing under `web/` changed.

## Amendments and Blockers

No amendment. Next: the owner authorizes "Authorized: declare E2 look 13." The declaration preflight is rerun on the final clean HEAD first. Scoring needs its own separate authorization.
