# Session: V6 paused until the December 13 final close

## TL;DR

- **Worked On:** closing out the December 3 V6 sessions and recording the pause.
- **Outcome:** V6 is paused. Increment 1 (looks 1–2) and Increment 2 (looks 3–4) are scored. Increment 3's design is settled in its contract at `6854d17e`. The roadmap's next action now lists the three remaining gates.
- **Plan Contract:** [`docs/plans/2026-12-02/repeatable-signals-brief.md`](../../docs/plans/2026-12-02/repeatable-signals-brief.md) (ready for scoring approval); [`docs/plans/2026-12-02/simple-benchmarks.md`](../../docs/plans/2026-12-02/simple-benchmarks.md) (Implemented)
- **Approval / Status:** the owner settled Increment 3's three design decisions on December 3. Scoring approval is not given and must follow the verified close.
- **Blockers:** the December 13 final close (not yet run) and the owner's Increment 3 scoring approval.
- **Next:** verify the final close as described below.

**tags:** ["research", "v6", "handoff"]

## Context and Decisions

- The owner paused V6 until the December 13 final close is verified. Local `dev` was clean at `6854d17e`, 13 commits ahead of `origin/dev`. Nothing was pushed.
- The close and the Increment 3 scoring approval are separate gates. Neither implies the other.

## Work Completed

- `docs/planning/v6-roadmap.md`: the next action states the pause and the three ordered gates.
- This session log.

## Files Modified

- `docs/planning/v6-roadmap.md`: next action.
- `session_logs/2026-12-03/04-v6-pause-until-final-close.md`: this log.

## Validation

- [x] `uv run mkdocs build --quiet`
- [x] `git diff --check`

## Amendments and Blockers

- None. No contract changed in this closeout.

## Handoff Notes

- **Resume at,** in order:
  1. **Verify the final close.** After the Sunday 2026-12-13 run, confirm on `/api/health` that the week-15 final-close release is live with no later slate, and that the active release's revision manifest is the committed `conf/season/2026/revision_manifest_w16_v1.json`. A green workflow alone is insufficient, because later runs also finish green by skipping. See the end-of-season section of `docs/ops/weekly_runbook.md`. If the close is verified, update `docs/status.md` per its rules.
  2. **Get explicit owner scoring approval** for Increment 3 under the contract at `6854d17e`.
  3. **Execute the single historical look:**
     - build and test `scripts/research/repeatable_signals.py`
     - complete preflight receipts 1–5; the first is the read-only Preview mirror of the 2015–2019 and 2021 Silver `byplay` and `drives` partitions
     - compute the power proxy
     - commit the frozen declaration and pinned config
     - score once (family `v6_repeatable_signals`, expected ledger look 5)
     - record a nominate, defer or close decision for each measurement × unit
- **Watch out for:**
  - Read the November drive audit with a `season <= 2021` filter.
  - No 2022–2025 row enters the screen.
  - The integrity rule pauses interpretation if any within-season permutation control meets the nomination rule.
