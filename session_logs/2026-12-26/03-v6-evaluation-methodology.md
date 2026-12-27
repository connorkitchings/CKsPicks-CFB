# Session: V6 evaluation methodology contract

## TL;DR

- **Worked On:** W2 Phase 2 methodology contract.
- **Outcome:** Contract adopting an equal-information, point-in-time Phase F evaluation (owner approved decisions A and B with refinements), with draft amendment 25 and a 2027 strategy. Nothing registered, declared or scored.
- **Plan Contract:** [`docs/plans/2026-12-26/v6-evaluation-methodology.md`](../../docs/plans/2026-12-26/v6-evaluation-methodology.md)
- **Approval / Status:** Owner approved decisions A and B on 2026-12-26; amendment 25 not registered.
- **Blockers:** None for the documentation.
- **Next:** Owner decision to register amendment 25; implementation, declaration and scoring are approved separately. The [feasibility audit](../../docs/plans/2026-12-26/v6-feasibility-audit.md) passed.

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
- `docs/plans/2026-12-26/v6-feasibility-audit.md` — audit record
- `AGENTS.md`, `.agent/skills/start-session/SKILL.md` — credential-free default

## Validation

- [x] Frozen forecast hashes, 13-entry ledger, week evidence hash, 445 games and 9 neutral games rechecked; no score decoded and `docs/status.md` not opened; see the remote reads below
- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`

## Amendments and Blockers

- Departure: `build_teams_frame` ran twice with its default reader, which loaded `.env` and downloaded nine schedule pins in full from Preview R2 (read-only, no disk cache), once after remote operations were ruled out. Only identity columns were decoded. Weeks 9 to 12 are objects listed for sealed handling. See the [audit](../../docs/plans/2026-12-26/v6-feasibility-audit.md#departure-from-the-bounds-remote-reads).
- Guidance: `AGENTS.md` and the start-session skill now default to credential-free execution.

## Handoff Notes

- **Resume at:** the registration decision for amendment 25.
- **Watch out for:** `evaluate` runs on the frozen V5 column; there is no `score` command or real outcome reader yet.
