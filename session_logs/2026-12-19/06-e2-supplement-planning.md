# Session: E2 synthetic supplement planning review

## TL;DR

- **Worked On:** Documentation-only planning review of an outcome-blind, expanding-window synthetic supplement to the E2 feasibility study, plus a dated interpretation correction to the feasibility results.
- **Outcome:** Review written (Draft, owner review pending). The ratio, the four-quantity distinction and the interval-width figures in the closing memo are corrected. The completed study simulated a fixed 2022 fold applied to 2022 to 2025, not the expanding window look 13 will use. Planning projection for the supplement: about 7.1 CPU-hours mandatory, 7.4 with the optional Laplace block, under a 16 CPU-hour ceiling.
- **Plan Contract:** [`docs/plans/2026-12-19/e2-synthetic-supplement-review.md`](../../docs/plans/2026-12-19/e2-synthetic-supplement-review.md); feasibility contract unchanged (SHA-256 `4ab6b973…5c4e`).
- **Approval / Status:** Owner approved the planning review with corrections. No supplement execution, look 13, Phase F, 2026 data, Production or push is authorized.
- **Blockers:** None.
- **Next:** Owner decisions listed in section 5 of the review. Branch `connorkitchings/e2-supplement-review` is local only; nothing was pushed.

**tags:** ["research", "e2", "synthetic-supplement", "planning"]

## Context and Decisions

- Reproduced every quoted statistic read-only from the published synthetic study records (19,200 datasets). Fitted RMS per dataset is `sqrt(mean_d2)` from `oracle.json`; decision-interval half-width is `(R − L)/2` from `replicates.json`.
- Four cells of the gate decomposition differed by one hundredth from the planning draft (Holm and cumulative at interaction 0.8; placebo and stability at 0.4; stability at 1.5). The review uses the four-decimal reproduced values.
- Dated correction appended to the feasibility results; no historical number edited.

## Files Modified

- `docs/plans/2026-12-19/e2-synthetic-supplement-review.md` — new.
- `docs/plans/2026-12-19/e2-feasibility-results.md` — dated correction appended.
- `docs/plans/index.md` — one row.
- `session_logs/2026-12-19/06-e2-supplement-planning.md` — new.

## Validation

- [x] Ledger holds 12 looks (read-only); contract SHA-256 recomputed and unchanged.
- [x] `git diff --check`, `make check` (see the final report for the result).
- [x] Diff touches only `docs/` and `session_logs/`; nothing published, nothing run.
