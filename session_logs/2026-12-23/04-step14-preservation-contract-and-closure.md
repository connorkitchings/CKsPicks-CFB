# Session: Step 1.4 preservation contract and closure

## TL;DR

- **Worked On:** Actions artifact R2 preservation contract and offline tooling; `season_type`, 2026 classification and CFP ingestion in the coverage inventory; docs build fix; third live read-only inventory run.
- **Outcome:** Contract and create-only tooling done and tested. The 415 extra games are all postseason. 2026 classification is derived (775 `fbs_fbs`) but 2026 stays incomplete. CFP adds 8 games. No R2 write, no push.
- **Plan Contract:** [`actions-artifact-preservation.md`](../../docs/plans/2026-12-23/actions-artifact-preservation.md)
- **Approval / Status:** Owner-approved 2026-12-23 with four refinements (2026 stays incomplete; CFP keeps existing identities; postseason reported separately; serving-export callers stay compatible and provenance JSON is scanned).
- **Blockers:** Owner gates: fixed-term lock rule on `archives/actions-artifacts/v1/`, then live-write authorization.
- **Next:** Owner adds the lock rule and authorizes the write. Step 1.5 not started.

**tags:** ["step-1.4", "actions-artifacts", "r2", "season-type", "cfp"]

## Details

- New `actions_artifacts` archive mode and generic raw-object store methods; old serving-export names remain as aliases.
- Dry run on the real backup: 24 files, 0 mismatches, no network. ZIPs are only hashed (no `zipfile`).
- Evidence: `docs/plans/2026-12-21/evidence/coverage-inventory-run-season-type/`; local copy `artifacts/backups/coverage-inventory/2026-12-23-run3-season-type/`.
- Known gap: the 2026 incompleteness reason text is in code but the output still shows `catalog_ref_unresolvable`.
