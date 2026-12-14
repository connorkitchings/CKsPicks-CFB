# Session: V6 program owner decisions applied

## TL;DR

- **Worked On:** Recorded the owner's six decisions on the V6 research program and applied the drafted protocol amendments.
- **Outcome:** Amendment 1 (comparator: Operational V5) and amendments 12 to 17 applied in the protocol and `protocol.yaml`; Week 7 and R4 decisions recorded in their home documents; finalist cap set to 3 per target.
- **Plan Contract:** `N/A (fast path)` (documentation and protocol mirror only; no thresholds changed)
- **Approval / Status:** Owner decisions of 2026-11-24 (chat). Applied locally on `dev`, not pushed.
- **Blockers:** None. R4 implementation and Week 7 export changes each still need their own contract or Task 4 work.
- **Next:** Owner approves the first Phase 0 and Phase 1 contracts (research bucket and data mirror, benchmark ladder additions) after the 2026-12-13 final close.

**tags:** ["v6", "protocol", "decisions", "documentation"]

## Context and Decisions

- Comparator is Operational V5; Historical V5 stays the reproducibility reference.
- Week 7: reset market quotes only, using earlier quotes that meet the cutoff; stale lines accepted; missing stays missing; Week 7 stays in the export.
- R4 plus the quarter-line gate approved as the next-model scoring rule; a contract is still required to implement it.
- All six amendments applied; finalist cap is 3 per target with Holm.
- Blending counts as V6; Phase 4 reports blend and architecture results separately.

## Work Completed

- Added a dated applied-amendments entry to the research protocol and mirrored the keys in `protocol.yaml` (parses; seed and replicate count unchanged).
- Added decision entries to the holdout contract and the score attribution investigation.
- Replaced the open-decisions section of the program document with the recorded decisions.

## Files Modified

- `conf/research/offseason_2027/protocol.yaml` — comparator and amendment 12 to 17 keys
- `docs/plans/2026-11-12/02-offseason-research-protocol.md` — applied-amendments entry
- `docs/plans/2026-11-12/05-holdout-replay-readiness.md` — Week 7 resolution
- `docs/modeling/score_attribution_investigation_2026.md` — R4 decision
- `docs/planning/v6-research-program.md` — decisions section and status
- `session_logs/2026-11-24/03-v6-program-decisions.md` — this log

## Validation

- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`
- [x] `protocol.yaml` parses with `yaml.safe_load`; seed 20260928 and 2000 replicates unchanged

## Amendments and Blockers

- Amendment 1 and 12 to 17 applied. No threshold values changed.

## Handoff Notes

- **Resume at:** Drafting Phase 0 and Phase 1 contracts.
- **Watch out for:** Week 7 quote recovery is not yet attempted; whether earlier quotes with proven timestamps exist is unknown.
