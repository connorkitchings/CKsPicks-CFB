# Session: Step 1.5 sequence 9 certification and closeout

## TL;DR

- **Worked On:** manifest 9 append and projection (Package D2), the sequence 9 pin, certification and the records that close Step 1.5.
- **Outcome:** the ledger is at sequence 9 (102,955 events); R2, Preview and Production certify identically; Step 1.5 is complete.
- **Plan Contract:** [`docs/plans/2026-12-25/step15-migration-0032.md`](../../docs/plans/2026-12-25/step15-migration-0032.md)
- **Approval / Status:** owner approved each live gate and this closeout on 2026-12-26; Implemented.
- **Blockers:** none.
- **Next:** plan the W2 Phase 2 evaluation methodology contract.

**tags:** ["history", "step-1.5", "certification"]

## Context and Decisions

- Manifest 9 (140 schedule identities) was appended to R2 and projected to Preview and Production, verified at `138967cb`.
- The only change between that commit and the certified commit `df516ded` is the new pin file, so the certification code is unchanged.

## Work Completed

- Added `conf/history/certification_pin_seq9_v1.json`, cross-checked against the increment specification and the rebuild receipt.
- Certified a downloaded ledger copy, R2, Preview and Production: report `6cd10299d279b5a53416e8057f216be06b79426df95f43855eb26fa2c73c6259` from all four.
- Recorded [coverage and limitations](../../docs/plans/2026-12-25/evidence/step15-0032/README.md#coverage-and-limitations) and updated the roadmap and contract statuses.

## Files Modified

- `conf/history/certification_pin_seq9_v1.json` — sequence 9 pin
- `docs/plans/2026-12-25/evidence/step15-0032/` — report and limitations
- `docs/planning/project-roadmap.md`, `docs/plans/` status lines and index

## Validation

- [x] Acceptance script: four identical reports, two identical builds and SQL reconciliation each, both databases compared identical, registered counts matched, no outcome or performance field in the report
- [ ] `make check`, fresh clone and CI: run after this log is committed; results are reported in the session

## Amendments and Blockers

- None.

## Handoff Notes

- **Resume at:** W2 Phase 2 methodology planning (planning only; V6 research sessions skip `docs/status.md`).
- **Watch out for:** private evidence under `~/cks-private/` stays until a separate retention review.
