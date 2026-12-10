# Session: EPA Increment 9, pre-close local implementation

## TL;DR

- **Worked On:** Serving contract (`resume_v2`, migration 0030), set-aware validation, 2026 candidate builder and EPA input loading, parity script, automation guard, and the website reader.
- **Outcome:** Increment 9 pre-close implementation validated: `make check` and `make web-e2e` (558 passed, 10 skipped) pass; pinned-R 2021 CSVs are byte-identical.
- **Plan Contract:** [`docs/plans/2026-12-09/cfbfastr-epa-adoption.md`](../../docs/plans/2026-12-09/cfbfastr-epa-adoption.md#increment-9-pre-close-implementation)
- **Approval / Status:** Pre-close milestone only; Increment 9 stays open. Local, not pushed. `staging_set` held at `resume_v1`.
- **Blockers:** None before the close.
- **Next:** Wait for the verified close, then the 2026 candidate, parity, storage checks and the live Preview rehearsal.

**tags:** ["epa", "release", "web", "pre-close"]

## Amendments and Blockers

- Owner-approved 2026-12-10 and recorded in the contract: two-sided measurement identity (implemented in `check_epa_parity.py`); three-part rollback evidence replacing the Preview rollback in Increment 10 step 4.
- Fixed a false positive in the EPA matchup browser spec (`APPAppalachian` contains `PPA`).
- R `--season` change run: CSV parity passed; `session_info.txt` differs only in `generated_utc`.
