# Session: Step 1.5 Preview history projection

## TL;DR

- **Worked on:** Stage 6 Preview migration and load after owner confirmation of schema provisioning.
- **Outcome:** 0031 applied and six manifests reconciled. G3 awaits Production approval.
- **Contract:** [Step 1.5](../../docs/plans/2026-12-23/step15-game-history-ledger.md) and [evidence](../../docs/plans/2026-12-23/evidence/track-l-g2/README.md).
- **Approval:** The owner confirmed the Preview schema under A5. The contract remains In Progress.

## Work completed

Both role targets matched the prior Preview checks. All 32 local archive objects matched the verified R2 digests. Only 0031 was pending. The migration succeeded and the pipeline loaded 91,567 events. Reading the data again through a separate read-only connection confirmed the payloads, counts, head and ordered hash. The rerun added zero rows and serving metadata matched its baseline. Preview grew by 101,662,720 bytes.

## Files and validation

Updated the contract, roadmap, plans index, Preview receipt and G3 procedure. The live checks passed, as did the scoped documentation build, evidence scan and git diff check.

## Handoff

Resume with the G3 owner decision. Verify Production role permissions and capacity and review the Production-specific migration guard before applying 0031. Keep outcome ingestion and web publication under their separate gates.
