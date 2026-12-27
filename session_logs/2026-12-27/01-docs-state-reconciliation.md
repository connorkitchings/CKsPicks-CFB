# Session: Documentation and project-state reconciliation

## TL;DR

- **Worked On:** Entry points, roadmap, architecture pages, ledger and migration references, contract status lines and navigation.
- **Outcome:** Documents agree on the recorded state; V6 research sessions have one restriction in `AGENTS.md`, which now also names `docs/status_history.md`.
- **Plan Contract:** `N/A` (owner-approved plan in chat)
- **Approval / Status:** Plan and refinements approved by the owner; implemented. Documentation only.
- **Blockers:** None.
- **Next:** Owner decision on registering amendment 25.

**tags:** ["documentation", "roadmap"]

## Context and Decisions

- Recorded states are dated records. No remote state, CI run or ledger was re-checked.
- The 446 held games have schedule identities in the ledger with outcomes withheld; they are not the 445-game evaluation population.
- `contracts/README.md`, the research protocol, the runbook and approval boundaries are unchanged.

## Work Completed

- Research-access pointers, roadmap reconciliation, a data platform section on the release archive and history ledger, and dated clarifications on older contracts.

## Files Modified

- See the commit; documentation and `mkdocs.yml` only.

## Validation

- [x] `mkdocs build --strict` (offline scope)
- [x] `tests/test_data_first_documentation_authority.py`, `tests/test_repository_boundaries.py`: 30 passed (offline scope, tracebacks and summaries suppressed)
- [x] Relative links and anchors in changed Markdown, `.agent/` and `.codex/`: none broken
- [x] Leftover search, excluding the status pages: remaining hits are dated history or correct current statements
- [x] `git diff --check`

## Amendments and Blockers

- None.

## Handoff Notes

- **Resume at:** Session complete
- **Watch out for:** Not verified here: current CI, `origin` synchronization, Preview, Production and R2 state, the off-machine bundle copy, receipts for unchanged serving permissions, and whether the V5 guide or record methodology contain held-period results. The methodology contract's "Under C" and "Under D" hash-edit lists disagree; settle it in the amendment 25 approval. Nothing was pushed.
