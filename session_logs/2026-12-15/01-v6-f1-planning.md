# Session: V6 F1 rating-solver planning

## TL;DR

- **Worked On:** planned the F1 rating-solver experiment (research completion Phase B2) and persisted it as a Draft contract.
- **Outcome:** Draft written. No implementation, preflight, candidate scoring or declaration.
- **Plan Contract:** [`docs/plans/2026-12-15/f1-rating-solver.md`](../../docs/plans/2026-12-15/f1-rating-solver.md)
- **Approval / Status:** Draft. The owner approved persisting it on 2026-12-15 (documentation only).
- **Blockers:** None.
- **Next:** owner review of the Draft, including the open decision on a read-only mirror of lineage inputs from Preview R2.

**tags:** ["v6", "f1", "planning"]

## Context and Decisions

- The F3 disposition was accepted; F1 owns strength estimation and F3 the translation into points.
- First review: the owner approved the research direction and the three-arm architecture and required ten revisions.
- Second review: the owner approved persisting the revised Draft subject to corrections A–G.

Owner decisions (contract §15):

1. Keep the integrity pause for passing controls; the opponent-permutation control attributes no gain to prior anchoring automatically.
2. Accept the overall and early thresholds, pooled non-inferiority and per-season margin protections; review joint power before scoring.
3. Grid of `k` ∈ {8, 16, 32, 64, 128} by three γ values (75 configurations).
4. Venue stays in the solver; ratings are venue-neutral with no double adjustment.
5. Keep the six-hypothesis Holm family.

Required corrections, as incorporated:

| ID | Correction | Contract section |
|---|---|---|
| A | Comparator roles and a separate regular-season bridge, with a postseason dependency audit | §2 |
| B | Priors and regularization: `k_r / v0` is effective prior exposure, not a preserved V5 posterior | §3.6 |
| C | Uncertainty reported as a working covariance | §4 |
| D | Negative controls and their two distinct outcomes | §6 |
| E | Non-scoring preflight boundary | §10 |
| F | Survivor rule | §8 |
| G | Operational details: game-specific evidence cutoffs, tier-learning bounds and variance floors, FCS composite prior and predecessor treatment, cold starts, deterministic permutation fallbacks, the prior-weight proxy label, consistent approval wording, checks re-run after rebasing | §3.5, §3.7, §6, §9 |

## Work Completed

- Wrote the Draft contract and linked it from the plan index, docs navigation, V6 roadmap and research completion program.
- `docs/status.md` is unchanged because week state is unchanged.

## Files Modified

- `docs/plans/2026-12-15/f1-rating-solver.md` — new Draft contract
- `docs/plans/index.md`, `mkdocs.yml` — index row and nav entry
- `docs/planning/v6-roadmap.md`, `docs/plans/2026-12-14/v6-research-completion.md` — links to the Draft
- `session_logs/2026-12-15/01-v6-f1-planning.md` — this log

## Validation

- `uv run mkdocs build --strict`, `git diff --check` and `make check` run before the push.

## Amendments and Blockers

- None.

## Handoff Notes

- **Resume at:** owner review of the Draft (contract §14, approval 1).
- **Watch out for:** nothing beyond documentation is authorized.
