# Session: V6 evaluation methodology contract

## TL;DR

- **Worked On:** W2 Phase 2 methodology contract.
- **Outcome:** Contract adopting an equal-information, point-in-time Phase F evaluation (owner approved decisions A and B with refinements), with draft amendment 25 and a 2027 strategy. Nothing registered, declared or scored.
- **Plan Contract:** [`docs/plans/2026-12-26/v6-evaluation-methodology.md`](../../docs/plans/2026-12-26/v6-evaluation-methodology.md)
- **Approval / Status:** Owner approved decisions A and B on 2026-12-26; amendment 25 not registered.
- **Blockers:** None for the documentation.
- **Next:** Registration and offline implementation decision. The [feasibility audit](../../docs/plans/2026-12-26/v6-feasibility-audit.md) passed.

**tags:** ["v6", "methodology", "phase-f"]

## Context and Decisions

- Amendment 24 cannot reach 445 of 445 games. The frozen file already holds V5 for all 445 from pinned pre-cutoff inputs.

## Work Completed

- Wrote the contract, indexed it and updated the roadmap's W2 status and the decision log.

## Files Modified

- `docs/plans/2026-12-26/v6-evaluation-methodology.md` — new draft contract
- `docs/plans/index.md` — contract row
- `docs/planning/project-roadmap.md` — Phase 2 status and dashboard row
- `docs/decisions/decision_log.md` — owner decisions A and B

## Validation

- [x] Frozen forecast hashes, 13-entry ledger, week evidence hash, 445 games and 9 neutral games rechecked; no outcome or `docs/status.md` opened
- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`

## Amendments and Blockers

- Departure: `build_teams_frame` ran twice with its default reader and read nine schedule pins from Preview R2 (read-only, identity columns only), once after remote operations were ruled out. See the audit.

## Handoff Notes

- **Resume at:** the registration and implementation decision.
- **Watch out for:** `evaluate` runs on the frozen V5 column; there is no `score` command or real outcome reader yet.
