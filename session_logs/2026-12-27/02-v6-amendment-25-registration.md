# Session: V6 amendment 25 registration

## TL;DR

- **Worked On:** Decision C, registration of amendment 25 (Phase F equal-information evaluation).
- **Outcome:** Protocol clause and `protocol.yaml` mirror registered. Nothing activated, declared or scored.
- **Plan Contract:** [`docs/plans/2026-12-26/v6-evaluation-methodology.md`](../../docs/plans/2026-12-26/v6-evaluation-methodology.md)
- **Approval / Status:** Owner approved the revised registration plan on 2026-12-27 (decision C only).
- **Blockers:** `None`
- **Next:** Owner decision D, the offline implementation.

**tags:** ["research", "v6", "protocol"]

## Context and Decisions

- The text registered is the revised proposal reviewed by the owner; clause SHA-256 `5a5ae9e8e8e080eb10692251de3cbaa5796df9627c4d6e0c6f5312a8b7bfdb63`.
- The code still binds amendment 24, so a declaration refuses.

## Work Completed

- Appended amendment 25 to the research protocol and its mirror block to `protocol.yaml`, with no deleted lines.
- Updated the two protocol file-hash constants and added byte, clause, mirror and duplicate-key tests.
- Recorded the registration in the methodology contract, roadmap, plan index and decision log.

## Files Modified

- `docs/plans/2026-11-12/02-offseason-research-protocol.md`, `conf/research/offseason_2027/protocol.yaml` — amendment 25
- `scripts/research/phase_f_machinery.py` — two hash constants
- `tests/research/test_phase_f_comparator_binding.py` — amendment 25 tests
- `docs/plans/2026-12-26/v6-evaluation-methodology.md`, `docs/planning/project-roadmap.md`, `docs/plans/index.md`, `docs/decisions/decision_log.md` — state

## Validation

- [x] 257 Phase F tests passed; Ruff check and format, strict MkDocs and `git diff --check` passed, all without credentials
- No outcome, status page, Parquet or remote object was opened by hand; the strict MkDocs build reads the status pages, and its output was captured to a file.

## Amendments and Blockers

- `None`

## Handoff Notes

- **Resume at:** decision D.
- **Watch out for:** no recovery mechanism is built in C or D. V6 research sessions do not open `docs/status.md`.
