# Step 1.5 Track O: Preview projection request and remaining work

Status (2026-12-24): **awaiting the owner's decision. No Neon write has been made for outcomes.** The R2 ledger is at sequence 8 ([evidence](evidence/track-o-g4b/README.md)); Preview and Production hold sequence 6.

## Decision requested: Preview projection

1. **Offline change.** `scripts/ops/history_preview.py` is pinned to 91,567 events and the Track L baseline files. Change it to expect the verified sequence-8 baseline, with tests and independent review.
2. **Live load on Preview.** Read a fresh preflight, then load manifests 7 and 8 (11,248 events) as `cks_preview_pipeline`.

| Expected | Value |
|---|---|
| Events after the load | 102,815 |
| Head | 8, `b2b88fd9...1dac` |
| Content hash | `a2974a96...0bb47c` |
| Migration | none; 0031 accepts both new event types |
| Growth | about 15.6 MB (disposable PostgreSQL: 114.8 to 130.4 MB) |
| Preview size | last measured 556,367,872 bytes; about 572 MB after, against the 2,147,483,648 byte ceiling |
| Serving and activation data | unchanged, checked by digest |

**Irreversible:** `history.event` is append-only and the pipeline role cannot update or delete. A wrong load cannot be undone by that role.

The [0031 view limitations](step15-track-o-outcomes.md#known-limitations-of-the-0031-views) apply once outcomes are loaded. Loading does not expose them to the website.

## Later: Production projection (separate G3 approval)

After the Preview proof. `scripts/ops/history_production.py` takes its baseline from Track L receipts and expects 101,662,720 bytes of growth; both need the same offline update and review. Production was 547,110,912 bytes at the G4a run, about 563 MB after. Not requested here.

## Later: 140 schedule identities

46 FBS-vs-FBS postseason and 94 FBS-vs-FCS games of 2025 have results but no `schedule_game` event, so their season type is `UNKNOWN` in queries. The [identity-only proposal](step15-track-o-schedule-identity-proposal.md) needs its own read approval and its own append approval. Not requested here.

## Remaining Track O

- Preview and Production projection.
- 0031 view limitations, and whether draft 0032 is applied.
- The 140 schedule entries.
- An append tool for later increments; the G4b command writes only its seven objects.
- 2015 to 2024 outcomes (lake only, one season at a time, separate read approval).
- 2026 Weeks 7 to 15 outcomes stay held until Phase F releases them. CFP outcomes stay excluded and 8 CFP identities unverified. 2026 FBS-vs-FCS games are not in the ledger.
- Release bundles, the serving CSV export, 2026 lake outcomes and 19 other lake versions were not read; what they alone hold is `NOT_VERIFIED`.
- `identity_unmatched` is not measured.

## Remaining Track W and later stages

- Gap closure, including any 2026 dataset (stage 8, gate G5).
- Coverage certification report (stage 9).
- A methodology contract for reconstructed 2025 forecasts, then certification. Until then legacy forecasts stay archival and 2025 forecasts do not appear.
- Website: read access to `history` (the web role has none) and publication (stage 10, gate G6).
