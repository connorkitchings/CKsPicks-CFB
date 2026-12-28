# Session — V6 evaluation direction and foundation priorities

## TL;DR

- **Worked on** the [project roadmap](../../docs/planning/project-roadmap.md) and V6 handoff.
- **Outcome** — Execution paused before Decision E. The full 2026 season is the learning goal, the registered 445 games remain fixed, and 2027 supplies forward evidence.
- **Plan contract** — Documentation only. The [declaration contract](../../docs/plans/2026-12-27/v6-phase-f-declaration.md) remains paused after synchronization.
- **Approval** — The owner accepted the direction and order of work and deferred starting it.
- **Blockers** — Full-season replay coverage and current storage headroom remain unverified.
- **Next** — Wait for the owner to resume, then start the [read-only review](../../docs/planning/project-roadmap.md#foundation-and-replay-review).

**tags** ["v6", "planning", "evaluation"]

## Context and Decisions

The owner wants to understand what V6 would have predicted alongside V5 each week. A fair comparison needs evidence of the information available to both models. The additional storage flexibility makes it worth preserving original inputs and forecasts. Reuse the current architecture and address only demonstrated gaps.

## Work Completed

Aligned the decision record, roadmap, dashboard and contract entry points. Recorded the synchronization and CI state from the owner’s handoff. Separated replay readiness from remaining 2027 operations work.

## Files Modified

- `README.md`, `docs/planning/project-roadmap.md`, `docs/planning/v6-roadmap.md` and `docs/planning/v6-research-program.md` give future sessions the agreed starting point.
- `docs/decisions/decision_log.md` and `docs/plans/index.md` record the decision and contract status.
- `docs/plans/2026-12-26/v6-evaluation-methodology.md`, `docs/plans/2026-12-27/v6-amendment-25-offline-implementation.md` and `docs/plans/2026-12-27/v6-phase-f-declaration.md` reflect synchronization and the pause.

## Validation

- [x] Offline strict MkDocs build and rendered anchor checks.
- [x] 11 focused documentation and repository boundary tests.
- [x] `git diff --check`.

## Amendments and Blockers

No amendment or change in access. The registered methodology covers the frozen 445 only. The proposed wider replay needs its own coverage and methodology decisions.

## Handoff Notes

Resume with a short table of evidence, gaps, affected games and minimal fixes. Stop at the assessment. No laboratory, credentials, remote reads, declaration, scoring or infrastructure changes were part of this session.
