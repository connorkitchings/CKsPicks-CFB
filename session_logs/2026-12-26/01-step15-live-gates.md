# Session: Step 1.5 live gates A to C, sequence 8 certification and Package D1

## TL;DR

- **Worked On:** push of the offline `0032` package, the first three [live gates](../../docs/plans/2026-12-25/step15-live-gates.md), certification at sequence 8 and the reviewed manifest 9 specification.
- **Outcome:** Preview and Production are at `0032`; R2, Preview and Production certify identically at sequence 8; the 140 missing schedule identities are built and reviewed. Nothing has been appended to R2 or projected.
- **Plan Contract:** [`docs/plans/2026-12-25/step15-migration-0032.md`](../../docs/plans/2026-12-25/step15-migration-0032.md)
- **Approval / Status:** each gate approved separately by the owner on 2026-12-26.
- **Blockers:** none.
- **Next:** Package D2 (irreversible manifest 9 append, then projection), then a sequence 9 pin and certification.

**tags:** ["history", "step-1.5", "migration", "certification"]

## Results

| Gate | Result |
|---|---|
| Push and CI | `103db63d`; [run 51976058063](https://github.com/connorkitchings/CKsPicks-CFB/actions/runs/51976058063) passed, database job 733 passed on PostgreSQL 16.16 with no skips |
| Package A, Preview `0032` | PostgreSQL 18.7; `0031` verified first; applied; repeat applied none |
| Preview smoke test | `history.grade_audit_as_of(8)`: 8,862 records in 1.35 s |
| Package B, Production `0032` | PostgreSQL 18.7; `0031` verified first; applied; repeat applied none; `0032` verified; active release unchanged |
| Certification, sequence 8 | R2 70 s, Preview 38 s, Production 33 s; two identical builds and SQL reconciliation each; all reports `f0559f2a258b0ec915994b2aba9dfd6e44876e39100c7e067fc31d3796c3449b` |
| Package C, identity build | 10 references, 39 objects (74,802,195 bytes), one pinned lake object, 934 source games, two identical builds of 140 events (46 postseason FBS vs FBS, 94 regular FBS vs FCS) |

## Candidate specification

- Candidate SHA-256 `1eac68d30aab63a7405e1f459a1ae777e3b80d737dc4b76d2ff4f96ece446d4d`; five fields filled and marked reviewed in `conf/history/increments/manifest-0009-schedule-identity.json`.
- Plan: sequence 9, 102,955 events, 1,717 schedule events, 3 new objects.

## Context and handoff

- Private evidence: `step15-preview-0032`, `step15-production-0032`, `step15-cert-seq8`, `step15-identity` under `~/cks-private/`.
- `docs/status.md` was not opened; no score, grade or performance value was displayed.
- **Watch out for:** recheck the active Production release and both serving digests immediately before appending; the append cannot be undone.
