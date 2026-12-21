# Unified CFP record

## TL;DR

- **Worked on** CFP Games and Bracket presentation after the website release.
- **Outcome** One combined spread and total record, with the large methodology banner and mobile disclosure removed.
- **Plan contract** [CFP enhanced experience](../../docs/plans/2026-12-20/cfp-enhanced-experience.md), owner amendment dated 2026-12-21.
- **Approval** Owner requested both localized UI changes.
- **Next** Obtain release authorization for the isolated website follow-up.

## Changes

The record includes all graded playoff games. Existing forecast values, grades, flags and individual matchup provenance are preserved. The market-only view continues to omit the record. Responsive layout uses one compact card, while the bracket opens directly beneath the view controls.

## Validation

- Web lint, typecheck and publication tests passed.
- Full browser suite passed (561 passed, 10 skipped).
- `git diff --check` passed.
