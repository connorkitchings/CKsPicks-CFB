# Step 1.4 game coverage report, corrected universe (Phase 3)

Supersedes [`game-coverage-report.md`](game-coverage-report.md) (kept for audit). Produced from a second read-only live inventory on 2026-12-23 under [Amendment A1](game-coverage-inventory.md). The inventory is outcome-blind: identities, statuses, digests and counts only. Evidence is in [`evidence/coverage-inventory-run-fbs-involved/`](evidence/coverage-inventory-run-fbs-involved/); the first run's evidence stays in [`evidence/coverage-inventory-run/`](evidence/coverage-inventory-run/).

## What was wrong, and the fix

The first run's universe came from Silver `games`. `normalize_games` (`src/cks_picks_cfb/data/silver/builders.py:159`) already keeps only FBS-vs-FBS rows, so re-applying `normalize_fbs_involved_games` could not recover FBS-vs-FCS games. The corrected run reads the registered Silver dataset `fbs_involved_games` per season through the hash-verified identity reader and keeps its stored `population`. Silver `games` is used only for result presence. A season with no resolvable `fbs_involved_games` ref is reported as `universe_incomplete`, never filled from `games`. A game with no confirmed population is `unresolved`; nothing defaults to `fbs_fbs`.

## Validation of the run

| Check | Result |
|---|---|
| Runs | Two live runs, exit 0, `successful: true`, `validation: complete`; preflight all `ok` first |
| Reproducibility | All inventory partitions, manifest, core file, both snapshot diffs and the report are byte-identical across the two runs (only execution timestamps differ) |
| Lake snapshot | Clean: 0 added, removed, changed or incomplete; 11 objects first seen only as HEADs, as in the first run |
| Archive snapshot | Clean; 148 archive objects accessed, all covered |
| Neon | Preview and Production database size and all per-table write counters identical before and after |
| Scanner | Passed (outputs are written only after it passes) |

## Universe totals

| Scope | Games |
|---|---|
| all | 9,711 |
| `fbs_fbs` | 7,792 |
| `fbs_fcs` | 1,144 |
| `unresolved` | 775 |

`all` reconciles to `fbs_fbs + fbs_fcs + unresolved`.

Per season (2015-2019, 2021-2025): `fbs_fbs` 760 to 808 and `fbs_fcs` 98 to 126, no `unresolved`. Season 2026: no `fbs_involved_games` ref resolves (`catalog_ref_unresolvable`), so the season is `universe_incomplete`. Its 775 regular-season games come from the archived bundle schedule and are `unresolved` (`population_unconfirmed` = 775). No 2026 FBS-vs-FCS count is available.

**Not included: the 2026 CFP population.** Contract Section 3 requires the CFP slate (`web/src/data/cfp-2026.json` and pins) as a separate population. It is not ingested and is flagged `cfp_2026: cfp_population_not_ingested` in the run output. Its coverage is unverified.

## Reconciliation with the first run

For 2015-2025 every game of the first run's 7,377 is present in the new `fbs_fbs` scope, and 415 more are present (38 to 46 per season). All 415 sit in canonical week 1, and each season's count is close to that year's bowl-game count. This suggests postseason games that Silver `games` never carried; the inventory output does not carry `season_type`, so this is **not verified per game**. All 415 have `result_and_grading` `NOT_VERIFIED` because `games` lacks them. The 775 games of 2026 were `fbs_fbs` by default in the first run and are `unresolved` now. The first run's 124 orphan evidence entries (legacy Neon rows with no universe game) are now 0, consistent with those rows being FBS-vs-FCS games.

## Coverage by population (unique games)

| Category | `fbs_fbs` (7,792) | `fbs_fcs` (1,144) | `unresolved` (775) |
|---|---|---|---|
| Forecast | 762 `RECONSTRUCTED`; 7,030 `NOT_APPLICABLE` | 32 `RECONSTRUCTED`; 1,112 `NOT_APPLICABLE` | 775 `ORIGINAL_PUBLISHED` |
| Market | 762 `RAW_INPUTS_ONLY`; 7,030 `NOT_VERIFIED` | 1,144 `NOT_VERIFIED` | 775 `RAW_INPUTS_ONLY` |
| Result and grading | 762 `ORIGINAL_PUBLISHED`; 6,614 `RAW_INPUTS_ONLY`; 416 `NOT_VERIFIED` | 32 `ORIGINAL_PUBLISHED`; 1,112 `NOT_VERIFIED` | 775 `ORIGINAL_PUBLISHED` |
| Reproducibility | 7,792 `NOT_VERIFIED` | 1,144 `NOT_VERIFIED` | 56 `ORIGINAL_PUBLISHED`; 719 `VERIFIED_EQUIVALENT_COPY` |

Forecasts for FBS-vs-FCS games are mostly `NOT_APPLICABLE` as expected, but 32 (2025) are `RECONSTRUCTED` from legacy Neon replay runs, so the legacy runs did forecast some FBS-vs-FCS games. Their results are `NOT_VERIFIED` for 1,112 games because Silver `games` does not carry FBS-vs-FCS games; result presence for them needs `game_outcomes`, which this inventory does not read yet.

## Answers to the Section 13 questions (recomputed, 9,711 games)

- **Immutable original:** 775 games (2026, all `unresolved` population) have an original published forecast. None meets class B: `class_b_no_pins` 9,711, 775 blocked by E2-held pins and models, cutoff missing for 8,917, creation time missing for 1,177, cutoff after creation for 56.
- **Only equivalent copies:** 719 games in 2026. The 56 Week 5 games carry only the legacy attestation.
- **Need append-only results and corrections:** 1,569 games have original published results (762 + 32 + 775). 6,614 (2015-2024, `fbs_fbs`) have lake raw inputs only. 1,528 are `NOT_VERIFIED` for results (415 week-1 extras plus FBS-vs-FCS games). No corrections are recorded.
- **Lines retained pre-kickoff vs retrospective:** unchanged from the first run: 23,008 `retained_prekickoff`, 4,892 `cfbd_retrospective`, 0 `provenance_unverified`; 8,936 games untagged.
- **Only in one place:** 794 games (2025 forecasts: 762 `fbs_fbs` + 32 `fbs_fcs`) exist only in Neon. The 23 Actions artifacts are now preserved locally (see below), but not durably archived.
- **No forecast in any source:** 8,142 games (2015-2024 plus the 2025 games without a legacy forecast) are `NOT_APPLICABLE` by the 2026-only forecast scope.

Conflicts: 10,532 (8,174 `incomplete_market`, 1,563 `duplicate_record`, 794 `single_location`, 1 `orientation_flip`).

## GitHub Actions artifacts

All 67 runs of `weekly-season-update.yml` were listed per run (the earlier scan was capped at 500 of 1,264 repository artifacts). 22 runs have 23 unexpired artifacts; 45 runs have none. The 23 zip files were downloaded as raw bytes without opening them, and each SHA-256 equals the API digest. They are stored in a gitignored local backup directory with a `provenance.json`, read-only. Names, IDs, digests and sizes are committed in [`evidence/actions-artifacts-preservation.json`](evidence/actions-artifacts-preservation.json). The earliest artifact expired 2026-12-23T17:16:11Z, so the local copy is now the only copy of those receipts. The local backup is on one machine only.

## Minimum requirements for Step 1.5

1. **Preserve the Neon-only 2025 forecasts** (794 games) as immutable archive entries.
2. **Resolve the 2015-2024 lake market datasets** against the catalog so their lines can be tagged.
3. **Actions artifacts are preserved locally; decide durable archival** (for example R2 under the lock rule) and whether to inspect their contents.
4. **Register or build `fbs_involved_games` for 2026** (no ref resolves) so the 2026 universe is verified and its games leave `unresolved`.
5. **Verify the 415 week-1 extras** against `season_type` and decide how postseason games get a canonical week.
6. **Read `game_outcomes`** for results of FBS-vs-FCS and postseason games.
7. **Ingest the 2026 CFP population** from `web/src/data/cfp-2026.json` and its pins.
8. **Inspect the local data root** so absence can be asserted, or leave `MISSING` unclaimed.
9. **Close the class B gaps** (registered cutoff, creation time, E2-held pins) and **generate freeze receipts** for every new week.
10. **Define append-only storage** for published results and corrections, and **triage** the 1,563 duplicates and the one orientation flip.
11. The full 64 MiB partitions are not committed; they are kept locally and regenerate byte-identically while sources are unchanged.

## Remaining issues resolved (2026-12-23, third run)

Evidence: `evidence/coverage-inventory-run-season-type/` (local preserved copy `artifacts/backups/coverage-inventory/2026-12-23-run3-season-type/`, SHA-256 checked, mode 444). Two live read-only runs were byte-identical except the start and finish timestamps. Lake and archive snapshots were clean, Neon size and write counters were unchanged for Preview and Production, and the run validated as `complete`. The earlier runs are untouched. Numbers below that differ from the sections above supersede them.

**Totals (supersede the 9,711-game universe).** `all` 9,719 = `fbs_fbs` 8,567 + `fbs_fcs` 1,144 + `unresolved` 0 + `cfp_2026` 8. The previous `fbs_fbs` 7,792 plus 775 classified 2026 games gives 8,567, and the 775 games left `unresolved`.

**The 415 extra games are postseason.** `GameIdentity` now carries `season_type`. The 2015-2025 week-1 `fbs_fbs` games have 415 `postseason` games in total (41, 41, 40, 39, 40, 38, 42, 42, 46, 46 by season; 2020 is not in scope), matching the earlier per-season bowl counts. The check found no week-1 game with any other type than `regular` or `postseason`, so `non_postseason_extra_game_ids` is empty. Postseason identities are kept in the universe, and regular-season and postseason coverage are now reported separately (`coverage_by_season_type`). Existing research-eligibility rules are unchanged.

**2026 population is derived from classification but stays incomplete.**
- The 2026 bundle schedules classify 775 games as `fbs_fbs`, with 0 `fbs_fcs`, 0 `unresolved` and 0 excluded as non-FBS. All 775 are `regular`.
- This covers games present in archived bundles only. It does not independently establish the full FBS-involved regular-season population (for example FBS-vs-FCS games that never appear in a bundle), so 2026 remains `NOT_VERIFIED`. The run still reports the reason `catalog_ref_unresolvable`. The code also records that bundle classification is not an independent population; that reason text is not yet surfaced in the output document. Open item for Step 1.5 planning.

**CFP is ingested.** 8 games under population `cfp_2026`, `season_type` `postseason`, week 1, read through an allowlisted projection (`gameId`, `homeTeam`, `awayTeam`, `startDate`, `neutralSite`, `round`) with no outcome, line or prediction field read. None overlap existing identities, and where one does the existing identity wins. All five categories are `NOT_VERIFIED` for the 8 games. The file's `provenance` pins are recorded (`cfp_2026_pins_not_verified`), not checked.

**Actions artifacts.** Durable preservation is specified in the [preservation contract](../2026-12-23/actions-artifact-preservation.md). Offline tooling is done; the live write, readback, restore rehearsal and idempotent rerun were completed later on 2026-12-23 (manifest SHA-256 `9345b69f…f97a`; see the `session_logs/2026-12-23/05-actions-artifact-live-preservation.md`).

**Failed checks fixed.** `web/node_modules` installed (`make check` passes), and the `mkdocs build --strict` anchor now uses the slug `#amendment-16-2026-10-13-…`.
