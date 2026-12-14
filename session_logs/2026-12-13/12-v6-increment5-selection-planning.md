# Session: V6 Increment 5 selection planning

## TL;DR

- **Worked On:** drafted the expected-score selection contract.
- **Outcome:** one Draft contract. No fit, no score, no new evaluation read, no ledger look (ledger stays at 6).
- **Plan Contract:** [`docs/plans/2026-12-13/expected-score-selection.md`](../../docs/plans/2026-12-13/expected-score-selection.md)
- **Approval / Status:** Draft; awaits the owner.
- **Blockers:** None
- **Next:** the owner reviews the contract, including gates E2 and E3 and the winner rule's tradeoff.

**tags:** ["v6", "planning"]

## Context and Decisions

- Owner choices: a composite (P3 margin, R1 total) and one equal-weight blend enter; F1 and F3 are deferred; the round names a provisional parent.
- **P3 exclusion conflict.** The protocol's finalist cap, as applied on 2026-11-24, excludes P3 from 2026 finalists because its 2026 Weeks 0–6 were already scored, and keeps P3 for its 2027 forward test. A composite using P3's margin carries that exposure. The owner chose to let it compete in Increment 5 without being a 2026 finalist, so no protocol change is needed.
- Owner revisions before persistence: (1) the family gets its own negative-control decision; (2) the composite's claims are limited to what its components establish; (3) the winner rule is fully specified, with its tradeoff stated; (4) selecting a provisional winner is separate from qualifying it for Increment 6.
- Added while writing, for review: a composite win would probably be paused by the placebo rule, because the composite differs from its placebo only in the total and R1's totals were slightly worse than R0's in Increment 4. This follows from the approved rules; no rule changed.

## Work Completed

- Checked the three pinned input files' hashes and the power proxies against Increment 4's saved `metrics.json` (read only; no comparison was computed).
- Drafted the contract; updated the roadmap, plan index and docs navigation.

## Files Modified

- `docs/plans/2026-12-13/expected-score-selection.md`: new Draft contract
- `docs/plans/index.md`, `docs/planning/v6-roadmap.md`, `mkdocs.yml`
- `session_logs/2026-12-13/12-v6-increment5-selection-planning.md`

## Validation

- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`
- [ ] `make check` not run: documents only

## Amendments and Blockers

- None

## Handoff Notes

- **Resume at:** owner approval of the contract. The prompt below is used only after that approval.
- **Watch out for:** nothing is pushed. Any winner will be recorded as `blocked` for Increment 6 until an earlier-fold export of R1 is separately approved.

```text
I approve docs/plans/2026-12-13/expected-score-selection.md, including gates E2 and E3 and the winner rule's stated tradeoff. You are Terra. Record the approval in the contract, then use .agent/skills/implement-plan to implement exactly that contract: the SPA/MCS module, the runner and tests, the preflight receipts, the dated declaration commit, the single registered scoring look and the post-scoring checkpoint. A parity or coherence failure means no look is registered. Any change to a formula, claim, gate, winner rule or control returns to Sol. Commit locally; do not push.
```
