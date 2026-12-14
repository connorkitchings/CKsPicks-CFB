# Session: EPA adoption roadmap amendment

## TL;DR

- **Worked On:** Amending the cfbfastR EPA pilot contract and the V6 roadmap after the owner made descriptive EPA adoption the destination.
- **Outcome:** Amendment 1 recorded. Independent EPA becomes the standard descriptive measurement, replacing PPA in newly published descriptive surfaces including the 2026 website. Increment 5 gains coverage and exclusion-policy reporting, the exit gate becomes a decision gate, and increments 6–10 are outlined for a second contract. V6 Increment 4 resumes after the public EPA migration is verified.
- **Plan Contract:** [cfbfastR EPA adoption: pilot contract](../../docs/plans/2026-12-08/cfbfastr-epa-pilot.md#handoffamendments)
- **Approval / Status:** Owner decision, December 8. Documentation only.
- **Blockers:** None.
- **Next:** EPA Increment 2 (model pinning, Python adapter and R fixtures) in its own implementation session.

**tags:** ["planning", "epa", "v6", "docs"]

## Context and Decisions

- Destination: EPA replaces PPA in every newly published descriptive surface, whether or not it improves predictions. Original PPA, historical releases and their labels, frozen research, V5 predictions and the official 2026 record are unchanged.
- New owner decision 7: descriptive EPA adoption is the primary initiative. V6 Increment 4 resumes after production verification of the migration, with offensive success rate still nominated. Predictive use of cfbfastR EPA needs a separate research amendment.
- New owner decision 8: descriptive EPA generation stays separate from holdout evaluation; no 2026 forecast residual informs EPA methodology.
- The missing-data policy for aggregation is chosen at the decision gate from Increment 5 evidence. The trigger is the Increment 1 finding that 4.5% of eligible 2021 plays have no clock, while possession measurements void a team-game on one missing value.
- The Increment 2–4 technical design is unchanged; Increment 3 records the carried PPA-missingness item and Increment 4 notes exposure through the enriched play interface.

## Files Modified

- `docs/plans/2026-12-08/cfbfastr-epa-pilot.md`: title, destination, decisions 3, 7 and 8, Increment 3–5 additions, decision gate, adoption roadmap outline, Amendment 1
- `docs/planning/v6-roadmap.md`: next action, Increment 4 status, new "Descriptive EPA adoption (primary initiative)" section
- `docs/plans/index.md`: EPA row

## Validation

- [x] `git diff --check`
- [x] `uv run mkdocs build --strict` (no new link or anchor messages)
- [x] The contract names increments 6–10, the decision gate and Amendment 1; the roadmap no longer lists "Contract Increment 4" as the next gate.

## Amendments and Blockers

Amendment 1 to the pilot contract. No code, data, release, Neon or `contracts/` changes. Nothing pushed.

## Handoff Notes

- **Resume at:** EPA Increment 2 under the pilot contract.
- **Watch out for:** Increment 5 now reports coverage by situation, team and game, missingness concentration, complete possessions and team-games, both exclusion policies and their ranking effects, and scoring, turnover and possession-change reconciliation. Pushes stay held until the December 13 final close is verified.
