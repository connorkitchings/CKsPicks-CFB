# 2026-12-21 Session 07: Strategic roadmap realignment

Documentation-only consolidation. Nothing from the superseded plan for amendments 25 to 28, the 443-game mask or the D5 readback redesign was implemented.

## What was audited

Roadmap, planning, plan-index, decision-log and entry-point documents on `dev`, plus the infrastructure branch `infra/n1d-historical-backfill`, read only through `git show` and `git log` (its worktree was not touched).

## Contradictions found

- No document claimed to be the strategic roadmap; authority was split by domain.
- `docs/index.md` and `.codex/QUICKSTART.md` sent readers to `roadmap.md` and `data-first-football-forecasting-roadmap.md`, both historical by their own line 3.
- `v6-roadmap.md` contradicted itself and stopped at 2026-12-20; `v6-checkpoints.md` had a stale E2 section.
- `docs/plans/index.md` omitted the Phase F readiness review and the close-week replay defect note, and its line 7 contradicted its own E2 look 13 row.
- The N1a to N1d archive work is absent from `dev` documents; the offseason backlog's prune item has no archive gate.
- The decision log had no entry for V6, the amendments, the archive work or "R2 is the source of truth".

## Changes

- New `docs/planning/project-roadmap.md`: six phases, Phase 1 (permanent data foundation) active with a dependency-ordered sequence, three evidence classes, reconstruction as an option for Phase 2, dashboard, document map.
- Additive status banners on seven planning documents and the readiness review; navigation and authority pointers in `docs/index.md`, `docs/plans/index.md`, `mkdocs.yml`, `AGENTS.md`, `.codex/QUICKSTART.md`, `.codex/MAP.md`, `.agent/CONTEXT.md`, `docs/status.md`; one decision-log entry.
- Not touched: protocol, yaml, ledger, frozen artifacts, amendment 24 and the `EXPECTED_*` hashes.

## Outcome-filtered reading

No results were read and no outcome numbers are quoted. The status table uses deliverable counts only.

## Not independently verified on `dev`

The N1a to N1d status, the 27 runs, 11 irrecoverable runs, 3 Neon-only runs, 10 eligible bundles and the 269 MB local export come from infra-branch docs. The claim that the CFP data file is outside the release bundle is an unverified inference. "Stack and B have no eligible control" comes from the plan, not re-checked.

## Next action

Phase 1: write the merge contract for N1a to N1d (step 1.1) and obtain owner authorization to write to R2 for the N1d Phase 3 pilot backfill (step 1.2). Phase 2 (methodology contract) follows once Phase 1 is moving.
