# Session: F1 Amendment 2 draft and non-scoring evidence

## TL;DR

- **Worked On:** Drafted Amendment 2 to the F1 contract and built the analysis that supports it.
- **Outcome:** Evidence recorded. Recommendation: Policy B as an exploratory screen only. Neither policy is adopted; no candidate definition or retention rule changed.
- **Plan Contract:** [`docs/plans/2026-12-15/f1-rating-solver.md`](../../docs/plans/2026-12-15/f1-rating-solver.md)
- **Approval / Status:** Owner approved the session plan and the direction of the 2015 correction. Amendment 2 is a Draft; the contract stays In Progress.
- **Blockers:** None
- **Next:** Independent review of the draft and evidence, then the owner's decision on Amendment 2.

**tags:** ["research", "v6", "f1"]

## Context and Decisions

- No edits to `joint_solver.py` or `f1_rating_solver.py`; no `declare`, `score`, R2 access or 2026 data; nothing pushed.
- P-B reading ratified by the owner.

## Work Completed

- Amendment 2 draft: 2015 excluded from tier learning; secondary-protection Policies A and B; control reporting; limitations.
- Analysis script and tests; stage `f1-amendment2-analysis-cf5f8f509401`, rerun byte-identical.
- Finding not anticipated by the plan: without 2015 the FCS composite variance sits at the 0.05 floor from 2019.

## Files Modified

- `scripts/research/f1_amendment2_analysis.py`, `tests/ratings_lab/test_f1_amendment2_analysis.py` — new
- `docs/plans/2026-12-15/f1-rating-solver.md`, `docs/plans/index.md`, `docs/planning/v6-roadmap.md` — amendment and status

## Validation

- [x] `make test` (3,747 passed, 37 skipped), ruff, `mkdocs build --strict`
- [x] Two analysis runs, identical receipts
- [x] `git diff --check`

## Amendments and Blockers

- Amendment 2 (Draft) in the contract.

## Handoff Notes

- **Resume at:** independent review.
- **Watch out for:** an approved change needs a fresh preflight and receipt set before any declaration.
