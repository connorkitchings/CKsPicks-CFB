# Session: Increment 3 results and the local EPA audit

## TL;DR

- **Worked On:** Historical V6 screening and the first input audit for independent per-play EPA.
- **Outcome:** Offensive success rate advanced. Four measurement and unit pairs closed and nine were deferred. Six local seasons were audited without accessing Preview.
- **Plan Contract:** [Repeatable signals](../../docs/plans/2026-12-02/repeatable-signals-brief.md#results) and [cfbfastR EPA pilot](../../docs/plans/2026-12-08/cfbfastr-epa-pilot.md).
- **Approval / Status:** The owner approved the eight interpretations and one local score. The owner approved the pilot with three corrections. EPA Increment 1 remains in progress.
- **Blockers:** Six Silver plays pins and the 2021 provider ID and clock reconciliation remain open.
- **Next:** Verify the candidate source objects using read-only Preview access before starting EPA model work.

**tags:** ["research", "v6", "epa", "data"]

## Context and Decisions

Local research resumed independently of the December 13 operational close. The weekly job reads remote dev. Keep local changes unpushed until the final close is verified and the owner requests a push.

## Work Completed

- The earlier handoff declared the screen in `3f8e8fcf` and recorded results in `ae9c1edd`. Verified that ledger look 5 is the sole repeatable-signals entry, matches the declaration commit and passed integrity checks. No further scoring occurred. The results contract records the numerical warnings and finite-output checks.
- The pilot contract (`74438472`) identifies 2026 as the holdout, requires provider-keyed v2 identity and separates model parity in EPA Increment 2 from play-sequence parity in EPA Increment 3. Package and model redistribution terms are separate checks.
- The [audit](../../docs/plans/2026-12-08/cfbfastr-epa-evidence/input-audit.md) in `99eea6ef` verified 911,833 local rows. All six v1 partitions lack clock and provider identity. The census records two provider IDs for one retained sequence in game 401310699.

## Files Modified

- Research contracts, plans index, roadmap and success-rate threshold regression test.
- `scripts/research/epa/input_audit.py`, its focused tests and the Markdown and JSON audit evidence.

## Validation

- [x] Five focused audit tests passed, including corrupt input rejection and separate order and overtime reporting.
- [x] Strict MkDocs build and `git diff --check` passed.
- [x] `make check` passed, including 2,800 Python tests (15 skipped, 2,997 warnings), the web checks and build, and 14 dispatch tests.

## Amendments and Blockers

The 6A root omits Silver plays. The October census provides candidate keys and hashes for 2015–2019 and 2021. The local audit cannot verify these objects or recover discarded plays. This session excluded Preview reads, all lake writes, release changes and pushes.

## Handoff Notes

- **Resume at:** Configure `CFB_R2_PREVIEW_*` privately for the next read-only session. Verify the six sources and finish clock coverage and the 2021 v2 reconciliation before EPA Increment 2.
- **Watch out for:** Verify the December 13 final close against the committed Week 16 manifest and live Week 15 state per the weekly runbook. A green skip alone is insufficient.
- **V6:** Contract Increment 4 with the frozen offensive success-rate definition and checkpoint 4 prediction. Keep cfbfastR outside the existing screen.
