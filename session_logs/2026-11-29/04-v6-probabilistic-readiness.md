# Session: V6 probabilistic readiness review

## TL;DR

- **Worked On:** Planning review of what F5 (predictive distributions) and G1 (postgame win expectancy) work can start before the 2026-12-13 close, and what the data architecture needs.
- **Outcome:** Most work can start now as read-only lab work. Only pipeline, schema, Neon and 2022–2025 scoring looks wait. The architecture needs research-side additions only. Recorded the P6 MDE projection erratum.
- **Plan Contract:** N/A (fast path, documentation only)
- **Approval / Status:** Owner approved the plan in this session.
- **Blockers:** None for documentation. Owner must provision the research bucket for later work.
- **Next:** Draft the "V6 research foundation" contract (scoring module, ledger, forecast-parent schema, overtime fact, classification crosswalk) and an F5 amendment for the earlier-fold export.

**tags:** ["probabilistic", "f5", "g1", "planning", "data-architecture"]

## Context and Decisions

- Constraint: no significant data-architecture change before the conference championship games (2026-12-05).
- Decisions: store distribution parameters rather than PMF bins; label historical box-score rows "reconstructed" and do not re-ingest for timestamps; keep the probe script frozen and use a shared scoring module.

## Work Completed

- Wrote the readiness page and added it to navigation.
- Added an erratum under P6: projected MDEs used the reciprocal scale factor. Corrected P6(b): log loss 0.0017, Brier 0.0006, CRPS 0.0167. Observed intervals and the Amendment 18 floors are unchanged.

## Files Modified

- `docs/planning/v6-probabilistic-readiness-2026-11-29.md` — new planning page.
- `docs/research/probabilistic-modeling-2026-11.md` — P6 erratum.
- `mkdocs.yml` — navigation entry.
- `session_logs/2026-11-29/04-v6-probabilistic-readiness.md` — this log.

## Validation

- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`

## Amendments and Blockers

- None. The F5 earlier-fold export needs a small amendment before it runs.

## Handoff Notes

- **Resume at:** Drafting the foundation contract.
- **Watch out for:** Local `dev` is ahead of `origin/dev`; do not push during the Week 13 to 14 close or any weekly run.
