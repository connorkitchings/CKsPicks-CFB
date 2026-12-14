# Session: V6 model direction planning

## TL;DR

- **Worked On:** Persisted the owner's V6 model direction contract, strengthened with the architectural requirements from the owner's review.
- **Outcome:** Draft contract saved and linked from the plan index, roadmap and docs navigation. No specification written and no existing contract amended.
- **Plan Contract:** [`docs/plans/2026-12-14/v6-model-direction.md`](../../docs/plans/2026-12-14/v6-model-direction.md)
- **Approval / Status:** Draft. The owner authorized persistence only; the contract, the research completion program and the holdout Task 4 amendment all await approval.
- **Blockers:** None for the F3 possession preflight, which remains approved and next.
- **Next:** Owner approval of the model direction contract, then a fresh session to write `docs/planning/v6-model-specification.md` and the section 10 amendments.

**tags:** ["planning", "v6", "model-specification"]

## Context and Decisions

- Starting point: local `dev` at `61a1e9a0`, with the research completion program in Draft.
- Owner direction, 2026-12-14: V6 is a point-based predictive rating and forecasting system with four products (power ratings, team profiles, game projections, probabilities), governed by an objective hierarchy with predictive validity first.
- Incorporated from the owner's review: fixed requirements versus open research questions; mandatory product identities separate from the mandatory additive reference architecture (`E[A] = μ + O_A − D_B`); zero-mean, equally weighted, point-in-time centering of `O` and `D`; a Power Rating Construction and Validation stage with simple scores-only benchmarks first (reusing the existing ridge benchmarks where they qualify); stability, responsiveness, prior dependence and update value instead of stability alone; strength, style, context and uncertainty kept separate; special teams deferred; simpler architectures, separate validated forecasts or V5 retention all legitimate outcomes.

## Work Completed

- Saved the Draft contract with worked examples checked by hand (39–39 and 15–15 matchups, 36.5–24.5 projection, 31.5–22.5 style example).

## Files Modified

- `docs/plans/2026-12-14/v6-model-direction.md`: new Draft contract
- `docs/plans/index.md`: new row and a cross-reference on the research completion row
- `docs/planning/v6-roadmap.md`: direction pointer
- `mkdocs.yml`: navigation entry
- `session_logs/2026-12-14/02-v6-model-direction-planning.md`: this log

## Validation

- [x] `uv run mkdocs build --strict --quiet`
- [x] `git diff --check`

## Amendments and Blockers

- The docs site has no Mermaid or math renderer: diagrams render as source with a text version beside them, and equations are plain text. No infrastructure change was made.

## Handoff Notes

- **Resume at:** Session complete.
- **Watch out for:** This contract authorizes no experiment, data access, protocol change or Production change; the follow-up session also must not approve the research completion program or the Task 4 amendment.
