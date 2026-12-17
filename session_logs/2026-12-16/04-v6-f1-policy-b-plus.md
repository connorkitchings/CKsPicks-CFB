# Session: F1 Policy B+ comparison and input-only diagnostics

## TL;DR

- **Worked On:** Recorded the owner's approval of most of Amendment 2, compared Policy B+ with A and B, and diagnosed the pooled-FCS prior and control P-C.
- **Outcome:** Recommendation: Policy B+ as an exploratory screen. The declared rule was missed on cost (5.2 points against 5 in one of 15 exact cells), so it is a judgment. No policy is adopted.
- **Plan Contract:** [`docs/plans/2026-12-15/f1-rating-solver.md`](../../docs/plans/2026-12-15/f1-rating-solver.md)
- **Approval / Status:** Owner approved the session plan after an independent review. Amendment 2 stays Draft; the contract stays In Progress.
- **Blockers:** None
- **Next:** Owner chooses B or B+, then approves implementation.

**tags:** ["research", "v6", "f1"]

## Context and Decisions

- Approved by the owner: excluding 2015 only from tier learning, the P-B reading, the numerical-warning finding (future runs keep finite-value checks and warning monitoring), and the unchanged venue, thresholds, early rules, Holm families, season protections, controls and adoption rules.
- No edits to `src/`, `conf/` or `f1_rating_solver.py`; no declaration, scoring, 2026 data, R2 or push.

## Work Completed

- Policy B+, survivor-harm accounting and paired B+ minus B in the analysis script.
- Two input-only receipts: `fcs_composite.json` and `p_c_diagnostic.json`.
- Evidence and recommendation recorded in Amendment 2.

## Files Modified

- `scripts/research/f1_amendment2_analysis.py`, `tests/ratings_lab/test_f1_amendment2_analysis.py`
- `docs/plans/2026-12-15/f1-rating-solver.md`, `docs/plans/index.md`, `docs/planning/v6-roadmap.md`

## Validation

- [x] `make test` (3,758 passed, 37 skipped), ruff, `git diff --check`
- [x] Two analysis runs from a clean commit, identical receipts
- [x] Policy A and B probabilities and the tier, control and numerics receipts unchanged from the previous stage
- [x] `make check` on `dev`

## Amendments and Blockers

- Amendment 2 (Draft) in the contract.

## Handoff Notes

- **Resume at:** retention-policy decision.
- **Watch out for:** an approved change needs a fresh preflight and receipt set before any declaration. Runs need `CFB_LAB_LOCAL_ROOT=$HOME/cfb_ratings_lab_v6`.
