# Session: V6 model specification and documentation alignment

## TL;DR

- **Worked On:** Implemented the approved V6 model direction contract (section 10 documentation work only).
- **Outcome:** Created the canonical V6 model specification, aligned the V6 planning documents, and amended the Draft research completion program in place (Amendment 1).
- **Plan Contract:** [`docs/plans/2026-12-14/v6-model-direction.md`](../../docs/plans/2026-12-14/v6-model-direction.md), now Implemented.
- **Approval / Status:** The owner approved it on 2026-12-14, including all five final refinements. The research completion program stays Draft with approval pending. The holdout Task 4 amendment stays Draft.
- **Blockers:** None for the F3 possession preflight, which is approved and is the next executable research task.
- **Next:** Run the F3 possession preflight in a fresh session. In parallel, the owner reviews the amended research completion program and the Task 4 amendment for approval.

**tags:** ["v6", "model-specification", "documentation"]

## Context and Decisions

- Starting point: local `dev` at `37381abc`, with the model direction contract in Draft.
- The new power rating construction and validation stage became Phase C of the research completion program. The old Phases C–E were relabeled D–F, and Amendment 1 records the mapping. Forecast constructions are always written "construction A/B/C" so they are not confused with phase letters.
- Finding: the frozen scores-only ridge already fits intercept + own offense + opponent defensive points allowed + home role. That is the additive reference form. It needs a sign flip and FBS re-centering, which do not change its forecasts. The specification names it as the first simple-benchmark candidate.
- Five ambiguities are recorded as open questions in specification section 11, not decided here:
  - where possession volume lives;
  - the home-field form;
  - the absence of a rating-scale target in the registered protocol;
  - which forecast is the F5 parent when two are maintained;
  - FCS rating form.

## Work Completed

- Wrote the specification: products, objective hierarchy, fixed requirements versus open questions, rating semantics and centering, mathematical guarantees, profiles, forecast architecture, uncertainty, special teams, acceptance criteria, research mapping and open questions.
- Checked every worked example by hand:
  - the 39–39 and 15–15 matchups;
  - the 36.5–24.5 projection, with a total of 61 and a margin of 12;
  - the 31.5–22.5 volume example, with a margin of 9 and a total of 54;
  - the centering reparameterization, `μ + O_A − D_B = m + o_A − d_B`.

## Files Modified

- `docs/planning/v6-model-specification.md`: new canonical specification
- `docs/planning/v6-roadmap.md`: what V6 is, the research-to-product mapping, the revised sequence and the new stage row
- `docs/planning/v6-research-program.md`: December 14 direction note, Phase 3b and the mapping rows
- `docs/planning/v6-inputs-and-outputs.md`: conceptual `team_power_rating_v1`; `forecast_parent_v1` unchanged
- `docs/planning/v6-checkpoints.md`: the five specification questions
- `docs/research/v6-ratings-architecture-design.md`: historical-status note
- `docs/plans/2026-12-14/v6-research-completion.md`: Amendment 1 (still Draft)
- `docs/plans/2026-12-14/v6-model-direction.md`: approval, Implemented, results
- `docs/plans/index.md`, `mkdocs.yml`: status and navigation
- `session_logs/2026-12-14/03-v6-model-specification.md`: this log

## Validation

- [x] `uv run mkdocs build --strict`: passes. Its INFO anchor notices come only from older, unrelated documents. All new anchors resolve.
- [x] `git diff --check`
- [x] Confirmed unchanged: scoring declarations, `protocol.yaml` thresholds, approved experiments, holdout permissions, model code and Production. No data was accessed.

## Amendments and Blockers

- None to the model direction contract. The phase relabel is recorded as an implementation choice in its results section.

## Handoff Notes

- **Resume at:** The F3 possession preflight (`docs/plans/2026-12-13/possession-team-score-preflight.md`).
- **Watch out for:** Confirming the rating scorecard on the 2026 holdout requires a protocol amendment before any holdout scoring. `docs/modeling/rating_system_requirements.md` still describes V5's per-possession semantics. The specification marks it as historical, but the file itself was not edited.
