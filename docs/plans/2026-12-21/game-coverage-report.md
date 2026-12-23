# Step 1.4 game coverage report (Phase 3)

> **Superseded 2026-12-23.** This report's universe was FBS-vs-FBS only (8,152 games), built from Silver `games`, which already drops FBS-vs-FCS games. Its claims that every season was verified and reconciled, and that the universe was the approved FBS-involved universe, are withdrawn. The corrected report is [`game-coverage-report-fbs-involved.md`](game-coverage-report-fbs-involved.md). This page and its evidence are kept unchanged below for auditability.


Produced from the Phase 2 read-only live inventory of 2026-12-23 under [Amendment A1](game-coverage-inventory.md). The inventory is outcome-blind: it holds identities, statuses, digests and counts, never scores or results. Evidence files are in [`evidence/coverage-inventory-run/`](evidence/coverage-inventory-run/); the full per-game matrices are in [`game-coverage-inventory-matrices.md`](evidence/coverage-inventory-run/game-coverage-inventory-matrices.md).

## Validation of the run

| Check | Result |
|---|---|
| Run outcome | Exit 0, `successful: true`, `validation: complete` (two runs) |
| Universe | 8,152 FBS-involved games over 11 seasons (2015-2019, 2021-2026); every season verified and reconciled; no `universe_incomplete` season |
| Lake snapshot | Clean: 0 added, removed, changed or incomplete; 20 objects first seen at read time were metadata-verified at read (`verified_at_read`); 11 objects were only HEADed (held keys and unread listings) |
| Archive snapshot | Clean on both prefixes (`season-releases/v1`, `serving-row-exports/v1`); 148 archive objects accessed, all covered by the snapshots |
| Neon writes | Both branches: `pg_database_size` and all 78 `pg_stat_user_tables` counters identical before and after each run, and between runs |
| Outcome-blind scanner | Passed (outputs are written only after it passes) |
| Reproducibility | The two runs produced byte-identical inventory partitions, manifest and report; only execution timestamps differ |
| Identity | Pipeline roles verified before every query; production reads under server-enforced read-only |

## Coverage summary (unique games, 8,152)

| Category | Result |
|---|---|
| Forecast | 775 `ORIGINAL_PUBLISHED` (all 2026); 762 `RECONSTRUCTED` (all 2025, Neon-only legacy replay runs); 6,615 `NOT_APPLICABLE` (2015-2024, outside the E1 forecast scope of 2026 only) |
| Market | 1,537 `RAW_INPUTS_ONLY` (2025 and 2026); 6,615 `NOT_VERIFIED` (2015-2024) |
| Result and grading | 1,537 `ORIGINAL_PUBLISHED`; 6,614 `RAW_INPUTS_ONLY` (2015-2024, lake games only); 1 `NOT_VERIFIED` |
| Reproducibility | 56 `ORIGINAL_PUBLISHED`; 719 `VERIFIED_EQUIVALENT_COPY`; 7,377 `NOT_VERIFIED` |
| Publication evidence | 775 games (2026) |
| Prospective freeze (class C) | 0 games |
| Point-in-time reconstruction capability (class B) | 0 games |

`MISSING` is not claimed anywhere: the local data root is not mounted and GitHub Actions artifacts were metadata-only, so those sources are incomplete inspections (16 in total).

## Answers to the Section 13 questions

- **Which games have an immutable original?** 775 games (all 2026) have an original published forecast in the locked archive. None meets class B: no game has complete model and pin verification (`class_b_no_pins` 8,152; 775 blocked because the pins are E2-held; registered cutoff missing for 7,390; creation time missing for 1,145; cutoff after creation for 56).
- **Which have only equivalent copies?** 719 games in 2026 are `VERIFIED_EQUIVALENT_COPY` for reproducibility (digests verified against the locked archive). The 56 Week 5 games carry only the retrospective legacy attestation, never a freeze receipt.
- **Which need append-only results and corrections?** 1,537 games have original published results and grades (2025 and 2026). 6,614 games (2015-2024) have only lake raw inputs with no published grade. No corrections are recorded for any game.
- **Which lines are retained pre-kickoff versus CFBD retrospective?** 23,008 line entries are `retained_prekickoff` (registered capture, row and fetch time before kickoff), 4,892 are `cfbd_retrospective`, 0 are `provenance_unverified`. All 775 2026 games have tagged lines. No 2015-2024 or 2025 game has a tagged line: for 2015-2024 the lake market datasets exist but no catalog reference resolves (`catalog_ref_unresolvable` in ten seasons), so those lines are `NOT_VERIFIED`.
- **Which records exist in only one place?** 762 games (2025 forecasts) exist only in Neon (`single_location`). 23 GitHub Actions artifacts of `weekly-season-update.yml` exist only as expiring artifacts; the earliest expires 2026-12-23 and the last 2027-01-13. Their contents were not downloaded.
- **Which universe games have no forecast in any source?** 6,615 games (2015-2024) have no forecast in any complete source; they are `NOT_APPLICABLE` by the 2026-only forecast scope, and absence is not asserted for the uninspected sources.

## Conflicts and vulnerabilities

- 8,913 conflict entries: 6,615 `incomplete_market`, 1,535 `duplicate_record`, 762 `single_location`, 1 `orientation_flip`.
- 124 orphan evidence entries, all from the production legacy tables, with no matching universe game.
- 272 games with `legitimate_differences` (different cutoff, market snapshot or model version). No `divergent_forecast` and no `precision_unresolved` entries.
- Class C: 719 games have no receipt; 56 are blocked by `legacy_attestation_not_receipt`; the rest are out of scope.

## Minimum requirements for Step 1.5

1. **Preserve the Neon-only 2025 forecasts** (762 games, legacy replay runs) as immutable archive entries, since they exist in one place.
2. **Resolve the 2015-2024 lake market datasets** against the catalog (register the existing objects or record why they are unregistered) so their lines can be tagged. Until then, their market status stays `NOT_VERIFIED`.
3. **Decide the Actions artifact question before expiry.** Inspect or download the 23 artifacts (separate authorization needed) or record them as lost. The earliest expires 2026-12-23. The metadata listing was marked incomplete, so confirm the count.
4. **Inspect the local data root** (`CFB_MODEL_DATA_ROOT`, currently unmounted) so absence can be asserted, or leave `MISSING` unclaimed.
5. **Close the class B gaps** for 2026 releases: record the registered forecast cutoff and creation time at publication, and resolve the E2 hold on model artifacts and pins before any claim of point-in-time reconstruction.
6. **Class C for new weeks:** generate a freeze receipt for every prospective week from now on. Do not retrofit receipts for earlier weeks; Week 5 remains a legacy attestation.
7. **Append-only results and corrections:** define storage for the 1,537 published results and for future corrections, which are currently empty.
8. **Triage** the 1,535 duplicate records, the 124 orphan entries and the one orientation flip before declaring a canonical record per game.
9. **Keep the inventory reproducible:** the full 64 MiB inventory is not committed. The core file, manifest (with per-season SHA-256 digests) and run evidence are. Re-running the Phase 2 command regenerates byte-identical partitions as long as sources are unchanged.
