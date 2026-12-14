# Session: V6 research program (documentation only)

## TL;DR

- **Worked On:** One reviewed program for post-season model work, joining the audit, the methodology survey, the 3-track design, the 2026-11-19 draft diagnostics and the approved protocol.
- **Outcome:** Added the program document and drafted protocol amendments 12 to 17 (not applied). No code, model, data or production change.
- **Plan Contract:** `N/A (fast path)` (documentation only; every experiment in the program still needs its own `docs/plans/` contract)
- **Approval / Status:** Owner approved the plan for a program document, drafted amendments and a session log. The program itself is Proposed until the owner approves it.
- **Blockers:** None for this change. Open owner decisions are listed in the program document, Section 9.
- **Next:** Owner reviews the program and decides on amendments 12 to 17, amendment 1 (comparator), the Week 7 cutoff violation and the R4 scoring rule.

**tags:** ["v6", "research-program", "protocol", "documentation"]

## Context and Decisions

- Power is the binding constraint: structurally different margin models have sigma 8.3 to 8.6, so a 0.20 gain is not detectable on 2022 to 2025. The program raises power (high-power intermediate targets, pooled rolling-origin evidence, blends) and does not loosen a threshold.
- Families and arms are declared up front to limit selection bias from running Track 1, 2 and 3 in sequence.
- The program adds an evidence hierarchy (E0 to E6) and requires each arm to declare its predicted locus.
- External rating-system claims not already in the survey are tagged `[S]` and were not re-fetched.

## Work Completed

- Wrote `docs/planning/v6-research-program.md`; baseline figures copied from the audit, survey and 3-track document with links.
- Appended "Proposed amendments 12 to 17" to the research protocol (append-only); `protocol.yaml` untouched.
- Added a nav entry and two one-line pointers.

## Files Modified

- `docs/planning/v6-research-program.md` — new program document
- `docs/plans/2026-11-12/02-offseason-research-protocol.md` — appended drafted amendments 12 to 17
- `mkdocs.yml` — nav entry under Planning
- `docs/planning/offseason-2027-backlog.md` — one-line pointer in section B
- `docs/research/v6-alternative-tracks-2026-11.md` — one-line pointer
- `session_logs/2026-11-24/02-v6-research-program.md` — this log

## Validation

- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`
- [x] Protocol diff shows only added lines

## Amendments and Blockers

- Amendments 12 to 17 are drafted, not applied. Amendment 1 (comparator) remains open.

## Handoff Notes

- **Resume at:** Owner review of the program document.
- **Watch out for:** No experiment runs before the 2026-12-13 final close and an approved contract; the Week 7 cutoff decision gates the holdout export.
