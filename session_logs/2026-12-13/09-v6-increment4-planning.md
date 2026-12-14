# Session: V6 Increment 4 planning after EPA

## TL;DR

- **Worked On:** drafted the three workstreams that resume V6, each with its own approval.
- **Outcome:** two new Draft contracts and one Draft amendment. No data was built, no forecast was computed and no code changed.
- **Plan Contracts:**
  - [`success-rate-ridge-comparison.md`](../../docs/plans/2026-12-13/success-rate-ridge-comparison.md) (first)
  - [Task 4 amendment in `05-holdout-replay-readiness.md`](../../docs/plans/2026-11-12/05-holdout-replay-readiness.md#task-4-amendment-full-2026-export-draft-2026-12-13)
  - [`possession-team-score-preflight.md`](../../docs/plans/2026-12-13/possession-team-score-preflight.md)
- **Approval / Status:** all three are Draft and await the owner.
- **Blockers:** None
- **Next:** the owner reviews the ridge contract, including δ = 0.05.

**tags:** ["v6", "planning"]

## Context and Decisions

- Both gates that held V6 have passed: the final close (`session_logs/2026-12-13/01-final-close.md`) and [EPA Production verification](../../docs/plans/2026-12-09/cfbfastr-epa-adoption.md#production-activation-results).
- Owner choices: Increment 2's scores-only ridge as the fixed recipe, team-score MAE as the sole primary metric, one scoring look, and three separate workstreams.
- **The ridge result will probably be labelled exploratory.** The published 2022–2025 ridge-versus-V5 interval implies a proxy minimum detectable gain near 0.18 team-score points, well above the proposed δ of 0.05. The variability of the corrected-versus-uncorrected difference is unmeasured and may be much smaller.

## Work Completed

- Drafted the three documents and updated the roadmap, plan index and docs navigation.
- Read one local lab file, the overtime quarantine list, to confirm the 24 games by reason.

Points added or changed beyond the approved plan, for review:

- The roadmap's foundation row said Increment 4 needs the overtime quarantines resolved. It now says the ridge comparison scores certified final points and does not wait on them.
- The F3 preflight proposes a support rule carried from Increment 3 (70% pooled, 50% per band).
- The roadmap cites the close receipt as a file path, because a link outside `docs/` fails the strict docs build.
- The Task 1 pin table already covers `w12_v1` and `w12_v2`, so the amendment adds `w13_v1` through `w16_v1`.
- The holdout exporter's command line passes no reader, so its quote-timestamp check does not run there.

## Files Modified

- `docs/plans/2026-12-13/success-rate-ridge-comparison.md`: new Draft contract
- `docs/plans/2026-12-13/possession-team-score-preflight.md`: new Draft contract
- `docs/plans/2026-11-12/05-holdout-replay-readiness.md`: Draft Task 4 amendment
- `docs/planning/v6-roadmap.md`, `docs/plans/index.md`, `mkdocs.yml`
- `session_logs/2026-12-13/09-v6-increment4-planning.md`

## Validation

- [x] `uv run mkdocs build --strict`, at each of the three planning commits
- [x] `git diff --check`
- [ ] `make check` not run: documents only

`uv run mkdocs build --strict --quiet` exits 0 even with a broken link. Use the command without `--quiet`, as `make check` and CI do.

## Amendments and Blockers

- None

## Handoff Notes

- **Resume at:** owner approval of each document. Each prompt below is used only after its own approval.
- **Watch out for:** nothing is pushed.

Prompt 1, ridge contract:

```text
I approve docs/plans/2026-12-13/success-rate-ridge-comparison.md, including δ = 0.05. You are Terra. Record the approval in the contract, then use .agent/skills/implement-plan to implement exactly that contract: the runner, tests and weekly assembly, the preflight receipts, the dated declaration commit, the single registered scoring look, and the post-scoring checkpoint. Any parity failure means no look is registered. If reuse needs an edit to scripts/research/repeatable_signals.py, stop and return to Sol. Commit locally; do not push.
```

Prompt 2, holdout export:

```text
I approve the "Task 4 amendment: full 2026 export" section of docs/plans/2026-11-12/05-holdout-replay-readiness.md. You are Terra. Record the approval, then use .agent/skills/implement-plan to implement Task 4 as amended. Task 2 stays out of scope. Use read-only access, and ask before any provider call. Report which completion state the export reached and name every week and input without timing proof. Commit locally; do not push.
```

Prompt 3, F3 preflight:

```text
I approve docs/plans/2026-12-13/possession-team-score-preflight.md. You are Terra. Record the approval, then use .agent/skills/implement-plan to implement exactly that contract: the coverage table and the overtime discrepancy receipt. No forecast, no scoring look, no ledger entry, no 2026 rows, and no change to the shared overtime facts stage. Commit locally; do not push.
```
