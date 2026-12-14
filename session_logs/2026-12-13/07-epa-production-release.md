# Session: EPA Production release

## TL;DR

- **Worked On:** Increment 10 step 5, on the owner's approval to go through Production.
- **Outcome:** passed. Production serves `production-season-2026-85c47f754f2351405181a679` (cfbfastR EPA). Web release PR #40 (`f736b41c`).
- **Plan Contract:** [`docs/plans/2026-12-09/cfbfastr-epa-adoption.md`](../../docs/plans/2026-12-09/cfbfastr-epa-adoption.md#production-activation-results)
- **Rollback:** `production-season-2026-82cd9df485bdbb2333cfff20` (PPA), owner only.
- **Next:** decide whether to set `CFB_WEEKLY_AUTOMATION_ENABLED` back to `true`; push these records.

**tags:** ["epa", "release", "production"]

## Work Completed

- Fixed the platform-dependent measurement digest test that failed CI (`8c01e375`).
- Applied migration 0030, merged PR #40, checked the new reader on the PPA release, released the EPA candidate, verified the database, the site and the `plan-only` skip (`49186030830`).

## Validation

- [x] Required CI checks passed on `8c01e375`. The non-blocking web dependency audit fails on development dependencies.
- [x] Release readback SHA-256 matches Preview.
