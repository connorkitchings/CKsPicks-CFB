# Session — V6 completion contract and governance freeze

## TL;DR

- **Worked On:** Consolidated the remaining pre-Phase F governance into one contract and applied the approved protocol amendments.
- **Outcome:** Protocol amendments 19 (Phase F freeze and confirmation rule), 20 (descriptive readouts) and 21 (claim-matched negative control, operative only on a PASS receipt) are recorded with a YAML mirror. Tasks 2–4 (historical scorecard, outcome-blind control validation, 2026 holdout inventory) are approved for execution.
- **Plan Contract:** [`docs/plans/2026-12-20/v6-completion-contract.md`](../../docs/plans/2026-12-20/v6-completion-contract.md)
- **Approval / Status:** Owner approved the bundled gate G1–G5 on 2026-12-20 with clarifications (inconclusive validation cannot activate amendment 21; inventory is read-only provenance and timing only; probability labels per model mean; separate authorization for real 2026 forecasts, Phase F scoring and promotion).
- **Blockers:** None for Tasks 2–4. Probable later blocker: Weeks 0–6 football-input timing proof (D7 stays a separate owner decision).
- **Next:** Execute Tasks 2–4 under the implement-plan skill.

**tags:** ["research", "v6", "governance", "phase-f"]

## Context and Decisions

The scientific review is not repeated. Amendment 21 was developed after the development results were observed and is not claimed to be stricter or looser. Validation criteria use Wilson bounds and a 100-replicate minimum denominator, so unsupported rates read INCONCLUSIVE. Original controls are disclosed and not rerun.

## Work Completed

- Wrote the contract with the frozen candidates, decision matrix, task table and sequence.
- Appended amendments 19–21 to the protocol and mirrored them in `protocol.yaml`.
- Updated the roadmap next-action paragraph and the research completion program status line.
- Added the plans index row.

## Files Modified

`docs/plans/2026-12-20/v6-completion-contract.md` (new), `docs/plans/2026-11-12/02-offseason-research-protocol.md`, `conf/research/offseason_2027/protocol.yaml`, `docs/plans/2026-12-14/v6-research-completion.md`, `docs/planning/v6-roadmap.md`, `docs/plans/index.md`, this log.

## Validation

- [ ] `git diff --check`
- [ ] `uv run mkdocs build --strict`
- [ ] Ledger holds 13 looks; no 2026 data, scoring or lab output was touched

## Amendments and Blockers

Protocol amendments 19–21 as recorded. No frozen experimental artifact changed.

## Handoff Notes

- **Resume at:** Tasks 2, 3 and 4 of the completion contract.
- **Watch out for:** `report` reproduces look 13 only at `ecf6be53`; no real 2026 forecasts or labels; Gemini's worktree stays untouched.
