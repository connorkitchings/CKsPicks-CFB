# Step 1.5: remaining work, Tracks O and W

> **Superseded in part (2026-12-25):** the current scope and order are in the [project roadmap](../../planning/project-roadmap.md) (section 8), the [Draft 0032 contract](../2026-12-25/step15-migration-0032.md) and Step 1.5 amendment A12. The text below is kept as the dated record.

> **Step 1.5 closed 2026-12-26** ([certification](../2026-12-25/evidence/step15-0032/README.md#certification-at-sequence-9-step-15-closeout)).


State (2026-12-24): R2 ledger, Preview and Production at sequence 8 ([next-session plan](step15-next-session-plan.md)).

## Track O

- [x] Production projection of sequences 7 and 8, verified ([evidence](evidence/track-o-production/README.md)).
- [ ] Delete the private run directories (retention condition met; owner to confirm).
- [ ] 0031 view defects and migration 0032 ([proposal](step15-track-o-view-defects-proposal.md)). Blocks every consumer of outcome data.
- [ ] 140 schedule entries ([request](step15-track-o-schedule-identity-proposal.md)): identity reads, build, R2 append, two projections.
- [ ] A general append tool for later increments; the existing commands are bound to specific objects.
- [ ] 2015 to 2024 outcomes, lake only, one season at a time (separate read and append approvals).
- [ ] 2026 Weeks 7 to 15 outcomes, held until Phase F releases them.
- [ ] Decide on the unread sources (release bundles, serving CSV export, 2026 lake outcomes, 19 other lake versions); their content stays `NOT_VERIFIED`.
- [ ] Measure `identity_unmatched`.
- [ ] CFP: 8 identities unverified, outcomes excluded.
- [ ] 2026 FBS-vs-FCS games are not in the ledger.

## Track W and later stages

- [ ] Gap closure, including any 2026 dataset (stage 8, gate G5).
- [ ] Coverage certification report (stage 9).
- [ ] Methodology contract for reconstructed 2025 forecasts, then `reconstruction_certification` events. 2025 forecasts stay hidden until then.
- [ ] Website read access to `history` and publication (stage 10, gate G6).

## Carried from Track L

56 freeze attestations `NOT_VERIFIED`; 3 catalog records without publication evidence; 9 bundle-only exceptions; Preview-only evidence `NOT_VERIFIED`; 2015 to 2024 quote ingestion undecided.
