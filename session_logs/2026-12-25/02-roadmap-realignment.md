# Session: Roadmap realignment and Step 1.5 implementation planning

## TL;DR

- **Worked On:** Documentation reconciliation after the accepted strategic review; revision of the paused migration `0032` draft.
- **Outcome:** Roadmap reorganized into three workstreams; Step 1.5 bounded (amendment A12); the offline package is a decision-complete contract, still Draft.
- **Plan Contract:** [`docs/plans/2026-12-25/project-roadmap-realignment.md`](../../docs/plans/2026-12-25/project-roadmap-realignment.md)
- **Approval / Status:** Owner approved the plan with eight refinements; Implemented (documentation). [`step15-migration-0032.md`](../../docs/plans/2026-12-25/step15-migration-0032.md) stays Draft.
- **Blockers:** None for documentation. Implementation needs the owner's approval of the Draft contract.
- **Next:** Repository synchronization checkpoint (roadmap section 8), then the offline package.

**tags:** ["planning", "history-ledger", "roadmap"]

## Context and Decisions

- Baseline local `dev` `3cc6bfbf`, clean. Decisions are listed in the realignment record.
- Edited `docs/status.md` by replacing its one strategic-direction line without printing the file.

## Validation

- [x] `uv run --offline mkdocs build --strict`
- [x] `git diff --check`; only documentation and guidance paths changed
- [x] One read-only independent review of the contract's new parts: five must-fix and six minor findings, folded in; the final edits were not re-reviewed
- [ ] `make check` not run (documentation only)

## Amendments and Blockers

- None.

## Handoff Notes

- **Resume at:** synchronization checkpoint, then the implementation prompt below.
- **Watch out for:** nothing was fetched, pushed, backed up, cleaned up or deleted; the three private directories and this docs worktree are preserved.

### Prompt: offline implementation (pasting it approves the contract)

```text
I approve docs/plans/2026-12-25/step15-migration-0032.md for offline implementation. Record the approval and set it In Progress.

Precondition: confirm the repository synchronization checkpoint (roadmap section 8) is done. If it is not, stop and ask whether I want it first or waive it.

Implement the whole contract (A migration 0032, B restricted-migration gate, C identity tooling and increment spec, D certification tool) in a worktree off local dev, with its tests, CI changes, private rehearsal, independent review, one final `make check`, evidence, session log, local commit and integration into local dev. Prepare the four approval packages.

Not authorized: live reads, R2 writes, remote database connections or migrations, dependency downloads, fetch, push, deletion (including the private directories), held outcomes, research changes. Stop and ask if the code contradicts the contract in a way an in-contract mechanical amendment cannot fix.
```

### Prompt: V6 methodology planning (independent)

```text
Plan the V6 evaluation methodology (roadmap workstream W2, Phase 2). Planning and documentation only.

Read AGENTS.md, docs/planning/project-roadmap.md (sections 4 to 7 and 9), the offseason research protocol and its amendments, docs/modeling/record_methodology.md and the December 21 Phase F documents. Do not open docs/status.md, anything under artifacts/ or private data directories, or any source holding 2026 results, grades or performance summaries; search documents by name and identifier, not with broad greps.

Deliver a Draft methodology contract that: states the candidate evaluation questions (as-served versus equal point-in-time information) and what each requires; defines the three evidence classes; designs an outcome-blind feasibility and evidence audit; says how that audit decides whether sealed input recovery is needed; lists the amendments and recovery rules that would need approval and registration before any recovery; covers market-grading, missing lines, neutral sites, team identity and corrections; records exposures; and keeps the sequence: audit, approvals, any sealed recovery, dataset verification and declaration, explicit holdout authorization, one registered evaluation, eligibility, 2027 strategy (which must not depend on 2026).

Do not edit the protocol or its YAML, register an amendment, access held data or the 57-row legacy Week 7 run, score anything, or push.
```
