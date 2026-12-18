# V6 forecast documentation

## Outcome

Clarified how Phase D selects expected scores and Phase E estimates the chance of winning. This documentation-only update leaves the [Phase E contract](../../docs/plans/2026-12-18/phase-e-predictive-distributions.md) and scoring rules unchanged.

## Changes and decisions

- Updated the [roadmap](../../docs/planning/v6-roadmap.md) and [specification](../../docs/planning/v6-model-specification.md) to distinguish research phases from product letters.
- Added a hypothetical normal-distribution example to [inputs and outputs](../../docs/planning/v6-inputs-and-outputs.md). Clarified that the current forecast supplies expected scores and Phase E models the margin directly.
- Updated the plan index and research completion program to reflect the rehearsal and P9.

## Validation and handoff

Verified both example probabilities with Python's NormalDist. Strict MkDocs build and git diff checks passed. No documentation blockers. Look 12 still requires separate owner authorization. No scoring or operational changes.
