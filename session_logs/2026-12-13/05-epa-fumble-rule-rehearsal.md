# Session: EPA fumble rule implementation and Preview re-rehearsal

## TL;DR

- **Worked On:** implemented the approved fumble coverage rule, built the second EPA candidate and re-rehearsed it on Preview.
- **Outcome:** passed. Preview serves `preview-season-2026-85c47f754f2351405181a679`. Production unchanged.
- **Plan Contract:** [`docs/plans/2026-12-09/cfbfastr-epa-adoption.md`](../../docs/plans/2026-12-09/cfbfastr-epa-adoption.md#fumble-rule-re-rehearsal-results)
- **Approval / Status:** owner approved the rule, the plan and continuing past the 0.008 EPA stop condition. Production needs separate approval.
- **Blockers:** none for the rehearsal.
- **Next:** owner decisions on PR #40, pushing `dev` and the Production release (Increment 10 step 5).

**tags:** ["epa", "release", "preview"]

## Context and Decisions

- Follows the [rule approval](04-neon-prune-and-fumble-approval.md). Weekly automation stays paused (`CFB_WEEKLY_AUTOMATION_ENABLED=false`).
- Two non-`Fumble` plays changed by up to 0.00847 EPA against a 0.008 stop limit; the owner chose to continue.

## Work Completed

- Implemented the rule and tooling (`e341bfde`) and pinned the second candidate manifest (`fac3a691`).
- Built, prepared, staged, gated, activated and verified the candidate. Numbers and amendments are in the contract's results section.

## Files Modified

- `src/cks_picks_cfb/epa/` (new `fumble.py`), `scripts/pipeline/build_epa_candidate.py`, `check_epa_parity.py`, `check_release_parity.py`, the R fixture scripts, tests, runbook.
- `conf/season/2026/revision_manifest_w16_epa_v2.json`.
- `docs/status.md`, the adoption contract, this log.

## Validation

- [x] `make check` (3468 passed, 19 skipped) on the implementation.
- [x] `git diff --check` and `mkdocs build --strict`.
- [x] EPA tables equal the candidate payload; retained PPA release unchanged.
- [x] `plan-only` run `49180987306` skipped.

## Handoff Notes

- **Resume at:** the owner decisions, then Increment 10 step 5 (Production).
- **Watch out for:** open PR #40 has `dev` as its head, so pushing local `dev` adds the EPA commits to that release PR. Preview cannot be rolled back with the current tooling. Long pipeline commands on a sleeping Mac time out; run them under `caffeinate -i`.
