# Session: Step 1.5 Track L archive and Preview preflight

## TL;DR

- **Worked on:** G2 conditional creation, verified R2 ledger, recovery drills and Preview preflight.
- **Outcome:** Stage 5 complete. Two fresh R2-only restores matched. Stage 6 stopped at migration 0031.
- **Contract:** [Step 1.5](../../docs/plans/2026-12-23/step15-game-history-ledger.md) and [evidence](../../docs/plans/2026-12-23/evidence/track-l-g2/README.md).
- **Approval:** Owner authorized Stages 5–6, the 160 MiB cap, nine exact bundle-only exceptions and one unlocked rehearsal object. A5 records the scope. Contract remains In Progress.
- **Blocker:** Preview migrator lacks database CREATE. Migration rolled back and remains pending.
- **Next:** Recheck Preview roles, target and migration history after owner provisioning. Apply 0031, project the verified chain and review the G3 Production decision.

## Context and decisions

- Local `dev` started at `f7c54e99`. Implementation commit `5b79df6c` was developed on `connor/step15-g2-g3`.
- The owner approved two distinct probes. An unlocked conditional put returned 412 and the locked scratch key returned a lock rejection. Both retained their original bytes. Nine specific archive manifests account for missing catalog rows. The disposable restore retains the original projected fields and separate disposition records.
- Two worker sessions hit their usage limits. The lead completed the implementation and live checks.

## Work completed

- Reproduced the four source stream digests, merged 91,567 events and verified the ordered projection hash. Production returned no dataset refs. The approved Preview exception supplied ten population refs. The 56 freeze attestations retain their unverified status.
- Archived six manifests, 20 segments and six finalization records. Verified every digest, exact bucket delta, independent readback and a no-op rerun. The two probes account for the remaining additions. The bucket holds 494 objects.
- Rebuilt twice from independent R2 downloads and git migrations. The 87 activation rows, 4 release rows, 1 policy row and 60 dispositions reconciled. All three legacy table digests and counts matched.
- Preview pipeline and migrator targeted the same database with matching applied checksums and only 0031 pending. PostgreSQL denied schema creation. The subsequent read confirmed unchanged size and migration history, absent history schema and missing CREATE permission.

## Files modified

- `scripts/ops/history_dry_run.py`, `history_ledger.py` and `history_preview.py` provide scoped source staging, ledger verification, recovery and Preview tooling.
- `src/cks_picks_cfb/season/history/`, the R2 transport and the migration CLI include probe, payload, recovery and target checks. Added regressions for lock-only failures, payload corruption and bundle mismatches.
- Updated the roadmap, plans index, contract and evidence. Raw files are held in private scratch storage.

## Validation

- [x] 901 focused tests, strict MkDocs, Ruff, contract checks, quality registry, evidence scan and git diff checks.
- [x] Live archive and independent restores verified.
- The initial `make check` ended with 6,125 passes, 21 skips and 17 failures. Sixteen tests required a CFBD key and one compared receipts across a local commit. A targeted rerun with a synthetic test key and fixed HEAD passed all 26 selected tests. Web lint, typecheck and publication tests passed. Turbopack failed to bind a worker port even on retry. The webpack production build and all 14 scheduler tests passed. The original full gate remains incomplete. The subsequent 26 projection and migration tests passed, including the restricted Preview migration rehearsal with an empty owner-provisioned schema.

## Handoff notes

- **Resume at:** Stage 6 Preview migration preflight. Preserve the committed ledger and use fresh read-only R2 retrieval for recovery. Never rerun the initial write.
- **G3:** Production requires explicit approval after Preview acceptance. Confirm schema permissions, storage and the exact migration ledger on Production before any authorized migration. If loading stops, verify the actual recorded head, reconcile its payloads against the archived prefix and continue only from a verified ancestor. Leave discrepancies for owner review.
