# Session: EPA Preview rehearsal

## TL;DR

- **Worked On:** activated the cfbfastR EPA candidate on Preview, verified it and recorded the results.
- **Outcome:** the listed Preview checks passed. Army and Navy team pages show no EPA/possession on the new release. Production unchanged.
- **Plan Contract:** [`docs/plans/2026-12-09/cfbfastr-epa-adoption.md`](../../docs/plans/2026-12-09/cfbfastr-epa-adoption.md#increment-9-preview-rehearsal-results)
- **Approval / Status:** owner approved the rehearsal plan; Production needs separate approval.
- **Blockers:** owner decisions below.
- **Next:** decide the fumble gap and the Army/Navy gap, then PR #40, push and Production.

**tags:** ["epa", "release", "preview"]

## Context and Decisions

- Started after the [final close](01-final-close.md). Weekly automation is paused (`CFB_WEEKLY_AUTOMATION_ENABLED=false`).

## Work Completed

- Prepared, staged, gated and activated `preview-season-2026-0b05a41b44b750330074c196` from commit `00abec1f`.
- Verified rows, health, pages, `plan-only` skip, rollback on a disposable database and storage. Numbers and deviations are in the contract's results section.

## Files Modified

- `contracts/migrations/0029_team_game_success_ot.sql`: restored to its applied bytes (`00abec1f`).
- `contracts/projection_sets.json` and web copy, `release.py`, tests: `resume_v2` staging (`785c7d64`, `f105c687`).
- `docs/status.md`, the adoption contract, this log.

## Validation

- [x] 24 release tables equal the candidate payload.
- [x] `test_owner_rollback_between_resume_v1_and_resume_v2`: 2 passed.
- [x] `plan-only` run `49127455086` skipped for the final close.
- [x] `make check`
- [x] `git diff --check`

## Amendments and Blockers

- Deviations are listed in the [results section](../../docs/plans/2026-12-09/cfbfastr-epa-adoption.md#increment-9-preview-rehearsal-results).
- Preview cannot be rolled back with the current tooling.

## Handoff Notes

- **Resume at:** the owner decisions, then Increment 10 step 5 (Production).
- **Watch out for:** open PR #40 has `dev` as its head, so pushing local `dev` adds the EPA commits to that release PR.

## Follow-up (same day)

- Fixed the Army/Navy unit profile: season and possession stats now fall back a week independently (`fe30e09d`). Checked on the local reader against Preview: both teams show EPA/possession and success rate; Texas is unchanged.
- Owner decision: the fumble-EPA rule returns to planning and blocks Production. The planning session is a separate task.
- Rewrote the title and description of PR #40 (`dev` to `main`) to cover the whole release; the local EPA commits and the fix are not in it. The active Production release already carries `ypp` values.
- Pushed the changelog fix `4a0a39d4` alone to `origin/dev`. CI runs `49128717575` and `49128723614` on it passed, apart from the non-blocking web dependency audit that already fails on `main`.
