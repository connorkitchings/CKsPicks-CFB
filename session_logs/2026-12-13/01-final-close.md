# Session: Final regular-season close

## TL;DR

- **Worked On:** ran the final regular-season close by owner dispatch instead of waiting for the noon Eastern schedule.
- **Outcome:** `production-season-2026-82cd9df485bdbb2333cfff20` / `preview-season-2026-82cd9df485bdbb2333cfff20` are active. Final 2026 V5 record: spread 383-379-12, total 378-393-2.
- **Plan Contract:** N/A (runbook operation, [End of the regular season](../../docs/ops/weekly_runbook.md#end-of-the-regular-season))
- **Approval / Status:** owner approved the dispatch and the push of the gate fix.
- **Blockers:** None
- **Next:** EPA post-close work on local `dev` per [the adoption contract](../../docs/plans/2026-12-09/cfbfastr-epa-adoption.md).

**tags:** ["operations", "release"]

## Context and Decisions

- The run was dispatched from the pushed `dev`; local `dev` (unpushed EPA work) stayed off the automation path.
- Storage before the close: Neon logical size Production 438.7 MB, Preview 373.4 MB (`pg_database_size` 415.8 / 350.5 MB).

## Work Completed

- Run `49064739151` stopped at the completed-week stability gate with 1548 differences, all false: score columns are float while any game is unplayed and integer once none is, and the gate compared them as text. Nothing was released.
- Fix `645ac33b` (`scripts/pipeline/verify_completed_week_stability.py` compares numeric columns by value, plus one test) was pushed to `dev` with owner approval, without a pull request. It must ride the next `dev` to `main` release.
- Run `49066684524` passed every step: Week 15 line capture, `revision_manifest_w16_v1.json` (commit `35b18a36`), prepare, parity, Preview, Production, health probe.
- Storage after the close: Neon logical size Production 548.4 MB, Preview 483.4 MB (read 2026-12-13T04:57Z); `pg_database_size` 525.4 / 460.5 MB.

## Files Modified

- `docs/status.md`: final release, week state, record and storage.

## Validation

- [x] `/api/health`: new release, Week 15, 1 of 1 predicted and lined. `dataAsOf` stays 2026-12-06T23:20:56Z, the Week 15 pregame cutoff.
- [x] Home page shows "Regular season complete" with the final record; the Model page covers 16 graded weeks.
- [x] `plan-only` run `49069526796` skipped with "the final regular-season close (week 15) is already live".
- [x] `make check` passed on local `dev` rebased onto `origin/dev`.
- [x] `git diff --check`
- [ ] The noon Eastern Worker dispatch on 2026-12-13 had not fired when this was written; it should skip for the same reason.

## Amendments and Blockers

- None

## Handoff Notes

- **Resume at:** EPA adoption Increment 9 post-close.
- **Watch out for:** open PR #40 has `dev` as its head, so pushing local `dev` adds the EPA commits to that release PR.
