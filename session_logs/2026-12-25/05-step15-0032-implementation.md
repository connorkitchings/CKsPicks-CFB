# Session: Step 1.5 offline package (migration 0032, gate, identity and certification tooling)

## TL;DR

- **Worked On:** the owner-approved offline contract, sections A to D, with tests, rehearsal, independent review and approval packages.
- **Outcome:** built, rehearsed on a full ledger copy and integrated into local `dev`. Nothing live ran and nothing was pushed.
- **Plan Contract:** [`docs/plans/2026-12-25/step15-migration-0032.md`](../../docs/plans/2026-12-25/step15-migration-0032.md)
- **Approval / Status:** approved for offline implementation on 2026-12-25; Implemented (offline). Amendments are recorded in the contract.
- **Blockers:** none for the offline work. Outcome data stays blocked for every consumer until `0032` is applied and verified on the branch it reads.
- **Next:** owner approval to push `dev`, so PostgreSQL 16 CI covers the new suites; then package A in the [live gates](../../docs/plans/2026-12-25/step15-live-gates.md).

**tags:** ["history", "step-1.5", "migration"]

## Acceptance

| Criterion | State |
|---|---|
| `0032` and its gate, tested on disposable PostgreSQL and rehearsed on a full ledger copy | Passed (PostgreSQL 14) |
| Identity tooling that builds exactly the 140 missing schedule events | Passed on synthetic inputs; the real read is package C |
| Reusable increment description and certification tool | Passed |
| Four approval packages | Written |
| `make check` on the finished tree | Passed: 6,655 Python passed, 53 skipped; web and dispatcher tests and builds |
| Independent review with no open must-fix | Passed; dispositions in the [evidence](../../docs/plans/2026-12-25/evidence/step15-0032/README.md) |

## Validation

- [x] CI database job against a throwaway local cluster, `-W error`: 733 passed, none skipped
- [x] CI general job command, `-W error` (Apple `matmul` warnings ignored on the command line only): 5,923 passed, 45 skipped
- [x] `make check` in an isolated environment with outbound network blocked
- [ ] PostgreSQL 16 or 18, Linux, `make web-e2e` (no web change), any live path

## Context and handoff

- `docs/status.md` was not opened.
- The first `make check` failed on a test that depended on `DATABASE_URL` being unset; fixed.
- A review subagent ran `env` by mistake, printing its process environment, including `SUPABASE_ACCESS_TOKEN`, into its local transcript. The owner should decide whether to rotate it.
- **Watch out for:** manifest 9 is irreversible; recheck the pinned Production release and serving digest immediately before appending.
