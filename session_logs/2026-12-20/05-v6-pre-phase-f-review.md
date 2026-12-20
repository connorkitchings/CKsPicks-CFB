# Session — V6 pre-Phase F scientific review and planning

## TL;DR

- **Worked On:** Read-only review of the full V6 research program after E2 look 13, and persistence of the review and remaining-work plan.
- **Outcome:** The leading expected-score research candidate is the Phase D blend plus the E2 additive layer, with the blend as the fallback finalist. Persisted as a Draft with decisions D1–D7 and contracts C1–C5.
- **Plan Contract:** [`docs/plans/2026-12-20/v6-pre-phase-f-review.md`](../../docs/plans/2026-12-20/v6-pre-phase-f-review.md)
- **Approval / Status:** Owner approved persistence on 2026-12-20 with D1, D4, D5 approved, D2 and D3 approved in part, D6 and D7 deferred. The contract stays Draft.
- **Blockers:** None for persistence. Unresolved owner decisions: the direct descriptive readout path, the Amendment 16 claim-matched control, any Weeks 7–15 amendment, and D6.
- **Next:** A C1 governance planning session.

**tags:** ["research", "v6", "planning", "phase-f"]

## Context and Decisions

Evidence came from the program and protocol documents, the Phase C, D and E and E2 contracts and results, the look 13 JSON outputs and the E2 decision code. Proxy estimates are labeled and carry no intervals. Causal claims about the additive layer are limited to incremental predictive information. The Amendment 16 draft is a draft: it was developed after the development results were seen, and it is not claimed to be stricter or looser than the current rule. Weeks 7–15 only evaluation is not a fallback and would need its own prospective amendment. 2026 is not treated as untouched.

## Work Completed

- Reviewed the research completion program, protocol amendments, holdout readiness contract and Phase C, D, E and E2 results.
- Checked how the look 13 placebo controls are constructed and what the registered outputs contain.
- Wrote the review contract with the scorecard, architecture assessment, Amendment 16 analysis and draft, probability and rating recommendations, Phase F path and contracts C1–C5.
- Assessed whether a direct readout of the frozen look 13 predictions needs a registered look, and recommended a pre-declared, hash-pinned readout contract for owner decision. It was not performed.

## Files Modified

`docs/plans/2026-12-20/v6-pre-phase-f-review.md` (new), `docs/plans/index.md`, this log.

## Validation

- [ ] `git diff --check`
- [ ] `uv run mkdocs build --strict`
- [ ] Ledger still holds 13 looks; no 2026 data or lab output was opened for this session

## Amendments and Blockers

No amendment to any frozen artifact, the protocol or its YAML.

## Handoff Notes

- **Resume at:** C1 governance planning, after the owner decides the unresolved items.
- **Watch out for:** do not run or alter look 13; do not access 2026 data; do not touch the `infra/n1b-r2-release-archive` worktree; `report` reproduces only at `ecf6be53`.
