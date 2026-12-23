# Track L dry run evidence, remediated run (supersedes parts of the first run)

Outcome-blind, read-only, redacted: counts, digests, sizes and set comparisons only; no row values. Nothing was written to R2, Neon, Production or the ledger. The ledger was written only to the fake R2 used by the tests. The first run's evidence stays unchanged in [`../track-l-dry-run/`](../track-l-dry-run/README.md), with each superseded finding marked there.

## What ran

- Pipeline order: `refs` (Production Neon, catalog snapshot), `lake` (lake token only), `r2` (archive read), forecast merge, `neon` (live-release forecasts, then markets and freeze attestations). Each stage ran in its own process under its own credential scope (`history-read`, `lake-read`, `archive-read`, offline); no stage held credentials of another family.
- Two complete passes produced byte-identical event streams and an identical ledger ([`determinism.json`](determinism.json)). Production write counters and database size were identical before the first pass, after it and after the second ([`neon-counters-diff.json`](neon-counters-diff.json)).
- The ledger (6 manifests, 91,567 events) loaded into disposable PostgreSQL twice from R2 only with equal counts and content hash ([`measurements.json`](measurements.json), `rebuilds`).
- Preview extra read, owner-authorized this session: the six columns `dataset`, `version_id`, `uri`, `content_sha`, `state`, `as_of` of the 10 Preview `catalog.dataset_versions` rows of dataset `fbs_involved_games`, because Production's catalog registers no such dataset. No other Preview table was read ([`receipts-summary.json`](receipts-summary.json), `preview_dataset_refs_read`).

## Owner corrections applied

1. **Publication provenance.** `ORIGINAL_PUBLISHED` is assigned only when the release itself shows Production activation (status `active`, `superseded` or `rolled_back` with an activation time). All 6,196 live-release publication attestations and the export's 3,056 Production-row attestations pass; none fell to `NOT_VERIFIED` (causes counted in the receipts). The 3,074 Preview-export rows stay `RECONSTRUCTED`.
2. **Freeze evidence.** `prospective_week_records` has 1 row. It is recorded as a `NOT_VERIFIED` reproducibility attestation of evidence type `neon_freeze_record_receipt_unfetched` (receipt not fetched, digest not checked) on each of its 112 forecasts (56 games). The row's own receipt URI is a `legacy-attestation-v1` key, which is why the `legacy_attestation_not_receipt` blocker applies; no other row exists, and the blocker is not applied by default. Nothing was promoted.
3. **Preview.** Preview evidence beyond the refs above was not read and stays `NOT_VERIFIED`. No evidence disposition is `irrecoverable` (0 rows): irrecoverability needs positive supporting evidence and none was found.
4. **Market lineage.** Links resolve on the exact forecast identity, source release and snapshot. All 24,041 links resolve (`forecast_not_in_ledger` 0, `ambiguous_forecast_identity` 0, `market_row_missing` 0, `release_pruned_without_export` 0). The 3,046 links of releases pruned from Neon resolve through the preserved serving-export market CSVs (hash-checked, column-projected, outcome and Preview files never opened).
5. **Audit history.** The first run is preserved; this directory is the remediated run.

## Dispositions (closed reason codes)

| Disposition | Reason | Count |
|---|---|---|
| `bundled` | `catalog_row_missing_for_bundle` | 9 |
| `bundled` | none (catalog row and bundle present) | 1 |
| `metadata_only` | `pointer_run_preserved_in_legacy_archive` | 45 |
| `metadata_only` | none (catalog row, no bundle) | 2 |
| `not_verified` | `publication_evidence_absent` | 3 |
| `irrecoverable` | none found | 0 |

The 45 activation pointers whose runs are preserved in the Track P archive are no longer labelled irrecoverable. The nine archived bundles without a catalog row are now explicit.

## Per-game reconciliation against the Step 1.4 third run

Source: preserved per-game inventory (`identity.game_id`, `identity.population`, `identity.season_type`, `category_summary.forecast`, `category_summary.reproducibility` only). Compared as sets of `(season, game_id)` with SHA-256 digests of the sorted keys ([`reconciliation.json`](reconciliation.json)). Games and forecast events are kept separate.

| Check | Ledger games | Inventory games | Sets equal |
|---|---|---|---|
| 2026 publication `ORIGINAL_PUBLISHED` | 775 | 775 | yes |
| 2026 forecast games | 775 | 775 | yes |
| 2025 forecast games (inventory `RECONSTRUCTED`) | 794 | 794 | yes |
| Schedule games emitted (2026 bundles, 8 CFP, 794 with 2025 forecasts) | 1,577 | 1,577 | yes |
| `population` and `season_type` of emitted games | 0 mismatches | | yes |
| Track P legacy rows (272 runs, 3,632 rows, 1,177 games) | all match | | yes |
| 2026 reproducibility `ORIGINAL_PUBLISHED` | 0 | 56 | **no** |
| 2026 reproducibility `VERIFIED_EQUIVALENT_COPY` (best status) | 775 | 719 | **no** |

Emitted schedule population: 775 `fbs_fbs` regular (`classification_derived_unverified`), 8 `cfp_2026` postseason (`cfp_2026_pins_not_verified`), 762 `fbs_fbs` and 32 `fbs_fcs` regular for 2025 (`registered`). The lake population read gives 8,936 registered games for 2015 to 2025 (7,792 `fbs_fbs` plus 1,144 `fbs_fcs`), matching the Step 1.4 third run; 8,142 are not emitted (2015-2024 identities stay lake-only; 2025 games without a forecast are also not emitted).

**Residual difference, explained by disposition.** The 56 games the inventory calls reproducibility `ORIGINAL_PUBLISHED` are exactly the 56 games with a recorded freeze attestation (set equal, digests in `reconciliation.json`). The ledger records them as `VERIFIED_EQUIVALENT_COPY` plus the unverified freeze attestation above; it does not carry the inventory's `ORIGINAL_PUBLISHED` because the receipt was never fetched or digest-checked and the row carries `legacy_attestation_not_receipt`. This is a deliberate downgrade, not a data loss. The 11 games that lacked original publication evidence in the first run now have it through the live-release forecasts (775 of 775).

## Storage measurements (feed G2)

| Event type | Count | Canonical bytes |
|---|---|---|
| `forecast_recorded` | 26,492 | 21,960,931 |
| `source_attestation` | 53,719 | 34,155,953 |
| `market_snapshot_recorded` | 9,775 | 7,418,473 |
| `schedule_game` | 1,577 | 935,342 |
| `activation_snapshot` | 1 | 15,291 |
| `catalog_snapshot` | 3 | 14,265 |
| **Total** | 91,567 | 64,500,255 |

Gzip of the same bytes is 24.2% (15.6 MB; would need a new schema version). Attestations per forecast 2.03; 9,252 published forecasts carry 24,041 market lineage attestations (1.996 per published forecast). R2 manifests and finalization records about 3.9 KB; no orphan segments. Neon `history` projection with indexes: 101,572,608 bytes (about 1.57 times the ledger). Track P legacy source blobs (1,965,875 bytes) are outside the ledger prefix budget. 2015-2024 quote history is unchanged from the first run ([`lake-quote-history.json`](lake-quote-history.json)): about 27,979 reference rows, roughly 21 MB at 759 bytes per event, not written.

### Budget check against the provisional 128 MiB (134,217,728 bytes)

| Item | Bytes |
|---|---|
| Present ledger | 64.5 MB |
| 2015-2024 quote history, if later ingested (estimate) | 21 MB |
| Orphan allowance (four 4 MiB segments) | 16.8 MB |
| One further season (about half of the present two-season ledger) | 32 MB |
| Headroom for outcome events and schema growth | 20 MB |
| **Total** | **about 154 MB (147 MiB)** |

**The provisional 128 MiB budget no longer covers the plan.** The first run measured 43.5 MB because it left out the live-release forecasts (4,650 forecasts, 6,196 publication attestations) and most market lineage (24,041 attestations against 4,890). The present ledger alone (64.5 MB) fits, but the full plan does not. A budget of 160 MiB (167,772,160 bytes) would cover it with about 13 MB spare; the Neon projection at that size would be roughly 240 MB on top of the 445 MB Production database. Final decision at G2.
