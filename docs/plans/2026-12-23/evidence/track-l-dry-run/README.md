# Track L dry run evidence (Stages 1b and 4)

> **Superseded in part (2026-12-23).** The remediated run is in [`../track-l-dry-run-remediated/`](../track-l-dry-run-remediated/README.md). This first run is kept unchanged as audit history; superseded findings are marked below with **[superseded]**:
>
> - 2026 population `unresolved` for all 775 games: **[superseded]** by `fbs_fbs` with `population_status` `classification_derived_unverified`, plus 8 CFP games and registered 2025 identities.
> - 56 reproducibility `ORIGINAL_PUBLISHED` games inferred from the legacy source class: **[superseded]**, the inference was removed; the 56 games carry an unverified freeze attestation.
> - 764 versus 775 publication games and the 11 games without publication evidence: **[superseded]**, 775 of 775 with verified release provenance.
> - Market lineage (9,285 links outside the ledger): **[superseded]**, all 24,041 links resolve.
> - Dispositions (45 `irrecoverable`): **[superseded]**, those pointers are `metadata_only` (runs preserved in the legacy archive).
> - Storage table and the 128 MiB recommendation: **[superseded]**, the remediated ledger is 64.5 MB and the full plan needs about 154 MB.


Outcome-blind, read-only, redacted: counts, digests, sizes and reconciliation only; no row values. Nothing was written to R2, Neon or Production. Events were built in a scratchpad and the ledger was written only to the fake R2 used by the tests.

## What ran

- Adapters against Production Neon (restricted pipeline role, server-enforced read-only session, `assert_neon_identity` first) under the `history-read` credential scope, and against the archive under `archive-read`. The two credential families never shared a process.
- Two complete passes produced byte-identical event streams and an identical ledger ([`determinism.json`](determinism.json)). Production write counters and database size were unchanged ([`neon-counters-diff.json`](neon-counters-diff.json)).
- The ledger (6 manifests, 60,472 events) loaded into disposable PostgreSQL twice with equal counts and content hash ([`measurements.json`](measurements.json), `rebuilds`).

## Event-type table

| Event type | Count | Canonical bytes |
|---|---|---|
| `forecast_recorded` | 21,842 | 18,190,975 |
| `source_attestation` | 28,372 | 17,637,874 |
| `market_snapshot_recorded` | 9,479 | 7,192,551 |
| `schedule_game` | 775 | 427,430 |
| `activation_snapshot` | 1 | 15,313 |
| `catalog_snapshot` | 3 | 12,785 |
| **Total** | 60,472 | 43,476,928 |

Segments are stored uncompressed; gzip of the same bytes is 24.1% of the size (10.5 MB) and would need a new schema version. Attestations per forecast: 1.30. Exact market snapshots: 9,479 for 775 games in 2026 and 794 games in 2025.

## Storage measurements (feed G2)

| Component | Bytes |
|---|---|
| R2 ledger segments | 43,476,928 |
| R2 manifests and finalization records | about 3,400 |
| Neon `history` projection (tables, TOAST and indexes) | 87,605,248 (about 2.0 times the ledger) |
| Track P legacy source blobs (already preserved, outside the ledger prefix budget) | 1,965,875 |
| Orphan segments in the dry run | 0 |

2015-2024 quote history ([`lake-quote-history.json`](lake-quote-history.json)): the catalog holds 27,979 `legacy_market_references` rows (7 versions), matching Step 1.4's 23,008 retained pre-kickoff plus 4,892 retrospective line entries. Lake object bytes were not measured (no lake requests were made). At the measured 759 bytes per exact snapshot event the history would add about 21 MB to the ledger. Not written.

### Recommended size budget

`max_ledger_bytes` = 134,217,728 (128 MiB). Assumptions:

| Item | Bytes |
|---|---|
| Present ledger | 43.5 MB |
| 2015-2024 quote history, if later ingested (estimate) | 21 MB |
| Allowance for orphan segments (four 4 MiB segments left by failed commits) | 16.8 MB |
| One further season of forecasts, attestations and snapshots (about 30 MB per season, extrapolated from 2026) | 30 MB |
| Headroom for outcome events (Track O) and schema growth | about 20 MB |

The budget counts segments, manifests and finalization records; the one-time conditional-create probe object is excluded. At the cap the Neon projection would be roughly 250 MB on top of the current 445 MB Production database; the owner should confirm that plan headroom before Stage 6.

## Reconciliation

Details in [`reconciliation.json`](reconciliation.json). Game counts and forecast-event counts are kept separate.

- Track P: 272 runs, 3,632 prediction rows and 1,177 games all match.
- Step 1.4: 794 games with 2025 forecasts and 775 games in the 2026 schedule match; the 2026 population is `unresolved` for all 775 (regular season only, `universe_incomplete`). 56 original published reproducibility games match, inferred from the legacy source class; 775 games carry an equivalent-copy attestation, which leaves 719 once the 56 are removed. The 7,377 `NOT_VERIFIED` games carry no events by design.
- Mismatch: 764 games have `ORIGINAL_PUBLISHED` publication attestations against 775 in Step 1.4. The other 11 games have only bundle and preview-export evidence. Step 1.4 took publication from Neon freeze-receipt rows that no adapter reads yet. Flags B and C were not assessed here.
- Catalog: 4 catalog rows, 87 activation pointers; dispositions are 1 `bundled`, 3 `metadata_only` and 45 `irrecoverable`. Nine archived bundles have no catalog row, which Stage 6's restore drill must account for.
- Market lineage links exist only for releases still in Neon, so no serving-export forecast carries lineage yet (9,285 links name forecasts outside the ledger).
