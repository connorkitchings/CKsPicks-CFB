# Session: Route local validation by what a push changes

## TL;DR

- **Worked On:** `make pre-push` now picks checks from the pushed range (`scripts/ops/pre_push_route.py`). CI is unchanged.
- **Outcome:** Implemented, corrected after review and merged into local `dev`; not pushed.
- **Plan Contract:** `N/A` (plan approved in the session)
- **Approval / Status:** Owner approved the plan and one CI rerun, then local integration after two corrections following an independent Codex review.
- **Blockers:** None
- **Next:** Owner decides when to push `dev`.

**tags:** ["tooling", "validation", "ci"]

## Context and Decisions

- Baseline `63bc08d8`. CI run `52228861587` attempt 1: "Python general tests" hit its 20-minute limit at 99% with no failure shown. Attempt 2 (same code) passed in 15 min 11 s (890.8 s of pytest). The limit was not changed; headroom is under 5 minutes.
- Both non-blocking dependency audits failed and were left alone.
- `tests/ratings_lab/test_phase_d_selection.py` accounted for 748 s of 3,373 s cumulative test time in that CI run.

## Work Completed

- After review: a detected queued or in-progress weekly run now stops the push, and `AGENTS.md` says when to run `make pre-push` by hand. Focused checks were rerun; the full gate result below was reused.
- Component Make targets, the router, two `gh run list` calls in the hook, guide updates and end-to-end routing tests.

## Files Modified

- `Makefile`, `.githooks/pre-push`, `scripts/ops/pre_push_route.py`, `tests/test_pre_push_routing.py`
- `AGENTS.md`, `README.md`, `.codex/QUICKSTART.md`, `.codex/MAP.md`, `.agent/CONTEXT.md`

## Validation

- [x] New routing tests and `test_repository_boundaries.py`: 47 passed (`-W error`)
- [x] `make check-quick`: 1.0 s
- [x] `make repo-tests`: 53 passed, 1.8 s; `make docs-code-tests`: 8 passed, 28.7 s
- [x] `make pre-push PRE_PUSH_RANGE=dev..HEAD`: passed in 347 s. Python 244 s (6,931 passed, 55 skipped), docs 6 s, web checks 18 s, dispatcher under 1 s, browser tests 79 s (561 passed, 10 skipped)
- [x] `git diff --check`

## Amendments and Blockers

- `src/cks_picks_cfb/ratings_lab/` routes as isolated research, but some tests directly under `tests/` import it; a ratings-lab-only push does not run them locally.

## Handoff Notes

- **Resume at:** Session complete.
- **Watch out for:** The CI general-test limit.
