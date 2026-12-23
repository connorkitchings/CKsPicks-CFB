# Session: Step 1.5 Track L remediation (stop at G2)

## TL;DR

- **Worked On:** Contract amendment A4, adapter fixes (live-release forecasts, freeze attestations, market lineage, schedule population, evidence dispositions, `lake-read` scope), per-game reconciliation and a repeated dry run.
- **Outcome:** Two byte-identical passes, Production counters unchanged, two equal disposable rebuilds (91,567 events), all 24,041 market links resolved, set equality with the Step 1.4 third-run inventory except 56 games explained by disposition.
- **Plan Contract:** [`docs/plans/2026-12-23/step15-game-history-ledger.md`](../../docs/plans/2026-12-23/step15-game-history-ledger.md) (A4)
- **Approval / Status:** No ledger write, no real conditional-create probe, no push.
- **Blockers:** G2 (owner): size budget (128 MiB is too small, 160 MiB suggested), real R2 probe.

**tags:** ["step-1.5", "track-l", "ledger", "g2"]

## Context and Decisions

- Production `catalog.dataset_versions` has no `fbs_involved_games` rows; the owner authorized reading the six columns of the 10 Preview rows of that dataset only.
- Owner corrections: publication needs verified release provenance; freeze receipts stay `NOT_VERIFIED` (unfetched); Preview evidence stays `NOT_VERIFIED`; ambiguous market links stay unresolved; the first dry run is preserved and marked superseded.
- Bug found in the runner: markets and freeze built their forecast index before live-release forecasts existed (9,285 false unresolved links). Fixed by running live releases first.
- Worker A first missed the export's market CSVs; fixed after a follow-up (3,046 pruned-release links now resolve).

## Work Completed

- Adapters, runner and tests; evidence in `docs/plans/2026-12-23/evidence/track-l-dry-run-remediated/`; original evidence marked superseded.

## Handoff Notes

- **Resume at:** G2, then Stage 5.
- The restored serving export (it held outcome CSVs, never opened) was deleted from the session scratchpad. The two dry-run passes remain in the scratchpad and hold counts, event streams and receipts only; the durable record is the evidence directory.
- Remaining G2 gates (owner): (1) size budget, since 128 MiB no longer covers the plan (about 154 MB needed, 160 MiB suggested); (2) verified conditional create, proven against the fake R2 only; (3) authorization of the real R2 conditional-create probe on a scratch key of the locked prefix. Open, not gating: 2015-2024 quote ingestion, the 3 `publication_evidence_absent` catalog rows, Preview-only evidence still `NOT_VERIFIED`.
- Local `dev` was fast-forwarded to `c1da1742` (outside this session); nothing was pushed.
- Next session resumes at Stage 5 only after G2 approval.
