# V6 Increment 4: ridge contract approval and Terra handoff

## Approval

On 2026-12-13 the owner approved [`docs/plans/2026-12-13/success-rate-ridge-comparison.md`](../../docs/plans/2026-12-13/success-rate-ridge-comparison.md) as written, including δ = 0.05 team-score points.

- The approval covers the ridge experiment only.
- The owner accepts that the result will likely be labelled exploratory and that the one look may end inconclusive.
- The implementation session scores in the same session if every preflight check passes.
- The holdout export amendment and the possession (F3) preflight stay Draft.

This session changed documents only: the contract's status and approval wording, the plan index, the V6 roadmap and the MkDocs nav. It implemented no runner, read no data and computed no forecast.

## Terra prompt (replaces prompt 1 in log 09)

```text
You are Terra. docs/plans/2026-12-13/success-rate-ridge-comparison.md is Approved (owner, 2026-12-13, including δ = 0.05). Use .agent/skills/implement-plan to implement exactly that contract: the runner, tests and weekly assembly, the preflight receipts, the dated declaration commit, the single registered scoring look, and the post-scoring checkpoint. If every preflight receipt passes, run the look in this session; if any parity check fails, register no look and report. If reuse needs an edit to scripts/research/repeatable_signals.py, stop and return to Sol.

Local dev has unpushed commits that hold the contract, so create your worktree from local dev (git worktree add), not from origin. Preview lake access is read-only (scripts/ops/with_preview_env.sh). The holdout export and the F3 preflight are not approved. Commit locally, merge into local dev, and do not push.
```
