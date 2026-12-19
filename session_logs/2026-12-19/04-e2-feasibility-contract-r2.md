# Session: E2 feasibility contract, revision 2

## TL;DR

- **Worked On:** Rewrote the non-scoring E2 feasibility contract as a self-contained revision 2.
- **Outcome:** Interactions centered; measurement, placebo-matching and synthetic specifications frozen; δ = 0.03 justified; data access split into three export allowlists. Approved for non-scoring execution once committed and validated. No execution, no look 13, no 2026 access.
- **Plan Contract:** [`docs/plans/2026-12-19/e2-feasibility-contract.md`](../../docs/plans/2026-12-19/e2-feasibility-contract.md)
- **Approval / Status:** Owner approved τ, δ, the budget (48 CPU-hours, 4 workers, 3 GiB), centering, the synthetic design and scrambles-as-rushes on 2026-12-19. Look 13, Phase F, 2026 access, Production changes and pushes are not authorized.
- **Blockers:** None.
- **Next:** A fresh implementation session executes the nine-step sequence in contract §15 after pinning the contract's commit and file SHA-256.

**tags:** ["research", "v6", "e2", "feasibility", "documentation"]

## Context and Decisions

- Starting point: `dev` at `77c6b20e`; the ledger has 12 looks. Codex reran `make check` at that commit and it passed.
- Review revision 3's no-intercept claim is superseded by centered interactions; recorded as an appended dated correction to the review (earlier sentences unchanged).
- The Phase E metric-key guard rejects keys containing `coverage`, `slope`, `gain` and `interval`, so real-stage exports use neutral names (contract §2).

## Work Completed

- Rewrote the contract (expected-pass initialization, construction and acceptance reliability, prior-only branch, placebo pool by donor team-week, synthetic oracle uncertainty, compute limits, durability pins).
- Appended the correction to the review; updated the plans index, Amendment 2 link and roadmap "Next action".

## Files Modified

- `docs/plans/2026-12-19/e2-feasibility-contract.md` — revision 2.
- `docs/plans/2026-12-19/e2-matchup-interaction-review.md` — appended correction only.
- `docs/plans/index.md`, `docs/plans/2026-12-14/v6-research-completion.md`, `docs/planning/v6-roadmap.md` — status lines.
- `session_logs/2026-12-19/04-e2-feasibility-contract-r2.md` — this log.

## Validation

- [x] `make check`
- [x] `git diff --check`
- [x] Diff touches only `docs/` and `session_logs/`; the review change is an append only.

## Amendments and Blockers

- None.

## Handoff Notes

- **Resume at:** Contract §15, step 1.
- **Watch out for:** No look 13, Phase F, 2026 data, Production changes or push; ledger stays at 12.
