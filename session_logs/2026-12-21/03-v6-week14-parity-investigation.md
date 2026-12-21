# Session: V6 Week 14 V5 parity failure, outcome-blind root cause

## TL;DR

- **Worked On:** Root-cause investigation of the Phase F V5 parity failure on game `401869534` (Indiana vs UCLA).
- **Outcome:** Cause found: the pre-cutoff schedule lists UCLA as home, every later schedule lists Indiana. V5 has no neutral-site rule, so the label swap moves the UCLA-perspective margin by 8.1976 and the total by 0.4421 (asymmetric total coefficients, not the offset). The reconstruction equals the served `98cfabfd` on all 444 Week 7-14 games within 7e-15.
- **Plan Contract:** [`docs/plans/2026-12-21/v6-week14-parity-root-cause.md`](../../docs/plans/2026-12-21/v6-week14-parity-root-cause.md)
- **Approval / Status:** Owner-approved with refinements 2026-12-21. Local commits on `connor/v6-week14-parity-investigation`, merged into local `dev`; not pushed.
- **Blockers:** Owner decisions listed in the report; served rows for Weeks 9-12, 15 and four Week 7 games need the Gemini archive.
- **Next:** Owner rulings, then implement the remediation (served-at-kickoff gate, identity-keyed outcome alignment, declaration team-frame binding).

**tags:** ["research", "phase-f", "v6", "parity"]

## Work

- `scripts/research/phase_f_week14_parity_audit.py` (one `worker-large` subagent) with synthetic tests; evidence JSON byte-identical across two runs (`bd4aa1b9…`).
- Root-cause report, session log, index row and remediation-contract pointer written in the main session.
- Read-only Preview database SELECTs of prediction and identity columns only; no Production access; Gemini's `n1a-local-release-archive` worktree untouched.

## Disclosure

A planning `grep` of `docs/status.md` printed line 28, which holds the Week 15 final score (public since 2026-12-13). It happened after forecast freezing (2026-12-20) and rule registration. No score was read afterwards and no performance quantity was computed. See the report.

## Validation

Tests (21), ruff, `make web-install`, `make check`, `uv run mkdocs build --strict`, `git diff --check` and the frozen-state invariants are recorded in the report's Validation section and below.
