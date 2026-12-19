# V6 matchup roadmap planning

## Outcome and authority

The owner requested documentation of the revised roadmap on December 19. Starting from clean local dev at `4310a8f3`, Sol recorded [draft Amendment 2](../../docs/plans/2026-12-14/v6-research-completion.md#amendment-2) and the [matchup agenda](../../docs/planning/v6-matchup-and-game-environment.md). Approval covers documentation only. Commit locally on dev without pushing.

## Decisions and changes

- Updated the roadmap, model specification, research program, inputs and outputs, checkpoints, completion program, plan index and MkDocs navigation.
- Prioritize one optional E2 comparison after Phase E, isolating interactions from individual team effects. Clock data is unpinned. Defer tempo if necessary and default E3 to the next cycle.
- No changes to Phase D or E declarations, scoring logic, ledger or operational state. No datasets accessed.

## Validation and blockers

Strict MkDocs build passed. Checked 332 local Markdown links and their anchors against rendered pages across the eight affected documentation pages. MkDocs still reports unrelated October anchor issues. Git diff whitespace checks passed. No documentation blocker.

## Handoff

Resume at the [Phase E authorization boundary](../../docs/plans/2026-12-18/phase-e-predictive-distributions.md). The new sequence and any research execution need separate decisions.

> Review the frozen Phase E contract and rehearsal log. Verify the checkout, pinned dependencies and look 12 prerequisites before requesting scoring authorization. Leave the holdout sealed. After Phase E, review draft Amendment 2 against the existing evidence and decide whether to commission an E2 feasibility contract. Do not run E2 or E3 under this roadmap.
