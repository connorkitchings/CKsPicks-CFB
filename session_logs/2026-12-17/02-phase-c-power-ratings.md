# Phase C power ratings — development decision

## TL;DR

- **Worked on** F1 closure and the full Phase C validation.
- **Outcome** Neither R0 nor F3-A validated. Operational V5 stays. No rating publication.
- **Plan contract** [Phase C](../../docs/plans/2026-12-17/phase-c-power-ratings.md), implemented under the owner's instruction to execute the complete phase.
- **Blockers** None to Phase D planning. Separate approval required for further research scoring.
- **Next** Prepare a Phase D contract for unrestricted football forecasts only.

**tags:** ["research", "v6", "power-ratings"]

## Context and decisions

Closed look 9 as no F1 survivor. R0 supplied both the simple decomposition and the margin-only benchmark after parity. F3-A passed the slope, component and comparative accuracy gates but missed bias and intercept. Reference the contract for frozen criteria and tables.

## Work completed

- Pinned local inputs, verified R0 and F3-A identities and archived component uncertainty with weekly ratings.
- Two identical preflights at f0853330. Committed the declaration and registered look 10 at abb85afd. Reproduced it at that commit. Verified the ledger chain, three child hashes, all snapshot links and scalar calibration checks.
- Recorded the evaluation, exposure and handoff. No R2 access, 2026 data, production actions or push.

## Files modified

Phase C research modules and tests, declaration, F1 and Phase C contracts, program, plan index, roadmap, docs navigation and this log.

## Validation

- [x] 21 focused tests, Ruff check and format check.
- [x] Full make check on local dev at the scoring commit.
- [x] Strict MkDocs and git diff checks on the final documentation.

## Amendments and blockers

No change to registered rules. Matrix multiplication warnings recurred. Finite outputs, parity, independent slope and intercept checks and immutable rerun passed. Sampling SDs are conditional and do not establish calibrated latent confidence.

## Handoff notes

No further evaluation of these ratings. The runner refuses a second look. Preserve the local lab artifacts. Start from the Phase D handoff in the contract. The 2026 holdout and all operational changes remain out of scope.
