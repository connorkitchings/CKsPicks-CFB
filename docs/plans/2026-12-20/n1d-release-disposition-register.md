# Historical release disposition register (2026 season, 27 runs, 42 bindings)

- **Status:** Final for Step 1.3 of the roadmap (N1d). Evidence-only: no Neon, R2 or `gh` access, no writes, no pruning, no reconstruction.
- **Date:** 2026-12-21
- **Contract:** `docs/plans/2026-12-20/n1d-historical-backfill.md` (owner decisions D5 to D9 recorded there)
- **Machine-readable form:** `docs/plans/2026-12-20/evidence/n1d-release-disposition-register.json`
- **Pinned inventory:** `session_logs/2026-12-20/n1d-02-inventory-report.json`, SHA-256 `d5ff01cbb983a397d12d41b015cd65d2ba36b8893e2aed5135d2fb40507aa00c`
- **CSV integrity re-hash:** `session_logs/2026-12-21/n1d-05-csv-export-integrity.json`, SHA-256 `ae0208d3cc4c0288a090c578f3feed3b153ed0f2fe43db2c11e659626b354b46`: 52 of 52 files match the committed digests (278,414,281 B)

A *run* is one prepared season run. A *binding* is one run released to one environment (Preview or Production). Disposition is assigned per binding, because two runs mix classes.

## 1. Summary matrix

| Binding disposition | Bindings | Runs | Run IDs (first 8 characters) |
|---|---:|---:|---|
| Archived and restored | 14 | 10 | `0b05a41b`, `12515832`, `2cdf8916`, `58b22e1d`, `7a59b8a9`, `85c47f75`, `a45c8f0d`, `ac3d6668`, `b1e0ac13`, `d0272a48` |
| Neon-only, preserved | 5 | 3 | `49d16064`, `82cd9df4`, `98cfabfd` |
| CSV export, preserved | 4 | 3 | `8b2ab3d1`, `98cfabfd`, `c660d8c8` |
| Metadata-only | 19 | 12 | `06917363`, `0a435fd6`, `3921681d`, `5d50a63e`, `923f3c7b`, `99c518e3`, `aca7b33d`, `b7bc98eb`, `ba909ab9`, `c660d8c8`, `d842113f`, `dfa7cc99` |
| Unreleased, never bound | 0 | 1 | `86927208` |
| **Total** | **42** | **27** | 26 runs have bindings; 1 run is unreleased |

The run counts in the disposition rows overlap because two runs mix classes (`98cfabfd`: Neon-only Production, CSV Preview; `c660d8c8`: CSV Production, metadata-only Preview). Runs by inventory class:

| Inventory class | Runs |
|---|---:|
| `COMPLETE_PREPARED_NEON_RETAINED` | 2 |
| `COMPLETE_PREPARED_PREVIOUSLY_PRUNED` | 8 |
| `COMPLETE_PREPARED_UNRELEASED_LOCAL` | 1 |
| `NEON_ONLY_MISSING_PREPARED` | 3 |
| `PRUNED_METADATA_ONLY_IRRECOVERABLE` | 11 |
| `PRUNED_WITH_CSV_ROW_EXPORT` | 2 |

Mixed runs in detail:

- `98cfabfd` is class `NEON_ONLY_MISSING_PREPARED`, but only its Production row is live in Neon. Its Preview row was pruned on 2026-12-13 into the CSV export.
- `c660d8c8` is class `PRUNED_WITH_CSV_ROW_EXPORT`, but only Production is in the CSV. Its Preview row survives only as metadata in the 2026-12-07 JSON export.

Live Neon rows as of the 2026-12-20 inventory: 8 (4 Preview, 4 Production). They are `85c47f75` (active in both), `0b05a41b` (superseded, Preview only) and the 5 prune-blocked rows.

## 2. Release-level versus game-level

This register answers a release-level question: for each retained historical release, does the exact prepared bundle exist, and if not, what survives?

Game-level coverage of predictions, scores, lines and grades is a different question, assessed by Step 1.4. *Metadata-only* means the original prepared bundle is unrecoverable. It does not mean the predictions are lost: they may survive in later bundles, the CSV export, `prospective_week_records`, published lake files or archived research CSVs. That is unverified here.

## 3. Dispositions by class

### 3.1 Archived and restored (14 bindings, 10 runs)

Owner decision D5: archived bundles are complete.

- All ten eligible bundles are in the canonical archive, passed independent readback re-hash, and were restored to a disposable database. Each binding's restored readback digest equals the pinned inventory digest and, where a live row exists, the live Neon digest (`14/14` match in the equivalence matrix).
- Evidence: pilot receipt `n1d-04b-canonical-backfill-pilot-receipt.json`, nine per-run write receipts `n1d-04c-canonical-backfill-remaining-write-receipt-<run>.json`, `n1d-04c-canonical-backfill-remaining-readback-rehash.json` and `n1d-04c-canonical-backfill-remaining-equivalence-matrix.json`, all under `session_logs/2026-12-21/`.
- Live Neon rows for `85c47f75` (both environments) and `0b05a41b` (Preview) remain. Their removal is not authorized by archiving and stays subject to future N2 rules.

### 3.2 Neon-only, preserved (5 bindings)

Owner decision D6: preserve; no pruning, no reconstruction.

- Bindings: `49d16064` Preview and Production, `82cd9df4` Preview and Production, `98cfabfd` Production. They stay prune-blocked.
- The prepared directory for these runs was never found, and re-preparing does not give identical bytes.
- **Requirement before any future removal:** an independently verifiable serving-data snapshot, taken read-only, with row counts and digests, stored durably and restore-checked. Defining that mechanism belongs to the N2/1.7 contract, not to a new contract here.

### 3.3 CSV serving-row export (4 bindings)

Owner decision D7: the CSV exports are preserved as original evidence, never replaced by reconstructed records.

- Bindings: `8b2ab3d1` Preview and Production, `98cfabfd` Preview, `c660d8c8` Production.
- **Current storage:** one local copy under `artifacts/season/2026/prune-2026-12-13/{preview,production}/` (27 + 25 CSVs, 278,414,281 B). The directory is gitignored.
- **Contents:** predictions, grades, market quotes and game results tables. Each environment's files hold two releases.
- **Integrity evidence:** the committed per-file SHA-256, size and row count in the inventory, plus the 2026-12-21 re-hash (52 of 52 match). `prune.py`, `preflight.json` and `after.json` had no committed digest; their digests are now recorded as a new baseline in the integrity file.
- **Durability risks:** a single disk; no off-machine copy; accidental `artifacts/` cleanup; no immutability.
- **Permanent-preservation requirements:** an off-machine immutable copy (for example a separate locked R2 prefix) with a digest manifest and a later readback verification. That needs an owner decision and R2 write access, and is out of scope now.

### 3.4 Metadata-only (19 bindings, 11 runs plus one Preview binding)

Owner decision D8: metadata is preserved; bundle loss is not the same as prediction loss.

- Scope: the 11 runs whose class is `PRUNED_METADATA_ONLY_IRRECOVERABLE` (18 bindings) plus `c660d8c8` Preview, which is in the 2026-12-07 JSON export only.
- Preserved: the committed JSON exports `session_logs/2026-11-15/04-preview-release-prune-export.json` and `session_logs/2026-12-07/01-neon-release-prune-export.json`, and the inventory digests and provenance. They are committed in git, so they are durable.
- The original bundles are irrecoverable. Recovering their game-level predictions is a separate question for Step 1.4.

### 3.5 Unreleased (`86927208`)

Owner decision D9: the unreleased bundle keeps its D3 exclusion. It was never bound to a release and is not archived. Its prepared directory is still local-only; that is a durability observation, not a backfill.

## 4. Per-binding table (42 bindings, grouped by run)

Columns: week, projection set, environment, inventory class, binding disposition, storage and availability, restoration and verification, next action. The JSON carries every field (limitations, retention restrictions, outstanding requirements, evidence references, all surviving digests).

| Run | Wk | Set | Env | Inventory class | Disposition | Storage and availability | Restoration and verification | Next action |
|---|---:|---|---|---|---|---|---|---|
| `58b22e1d` | 7 | core_v1 | preview | `COMPLETE_PREPARED_PREVIOUSLY_PRUNED` | Archived and restored | Original prepared bundle available (canonical R2) | Restored; readback `8a29de31…` matches; receipt `n1d-04c-canonical-backfill-remaining-write-receipt-58b22e1d.json` | No action. |
| `99c518e3` | 7 | charts_v1 | preview | `PRUNED_METADATA_ONLY_IRRECOVERABLE` | Metadata-only | Metadata only; bundle and serving rows unavailable | Not restorable; metadata digests only | No release-level action. |
| `a45c8f0d` | 7 | core_v1 | preview | `COMPLETE_PREPARED_PREVIOUSLY_PRUNED` | Archived and restored | Original prepared bundle available (canonical R2) | Restored; readback `58b86165…` matches; receipt `n1d-04c-canonical-backfill-remaining-write-receipt-a45c8f0d.json` | No action. |
| `d0272a48` | 7 | core_v1 | preview | `COMPLETE_PREPARED_PREVIOUSLY_PRUNED` | Archived and restored | Original prepared bundle available (canonical R2) | Restored; readback `e667c99c…` matches; receipt `n1d-04c-canonical-backfill-remaining-write-receipt-d0272a48.json` | No action. |
| `d0272a48` | 7 | core_v1 | production | `COMPLETE_PREPARED_PREVIOUSLY_PRUNED` | Archived and restored | Original prepared bundle available (canonical R2) | Restored; readback `e667c99c…` matches; receipt `n1d-04c-canonical-backfill-remaining-write-receipt-d0272a48.json` | No action. |
| `12515832` | 8 | resume_v1 | preview | `COMPLETE_PREPARED_PREVIOUSLY_PRUNED` | Archived and restored | Original prepared bundle available (canonical R2) | Restored; readback `43349ac3…` matches; receipt `n1d-04c-canonical-backfill-remaining-write-receipt-12515832.json` | No action. |
| `12515832` | 8 | resume_v1 | production | `COMPLETE_PREPARED_PREVIOUSLY_PRUNED` | Archived and restored | Original prepared bundle available (canonical R2) | Restored; readback `43349ac3…` matches; receipt `n1d-04c-canonical-backfill-remaining-write-receipt-12515832.json` | No action. |
| `2cdf8916` | 8 | resume_v1 | preview | `COMPLETE_PREPARED_PREVIOUSLY_PRUNED` | Archived and restored | Original prepared bundle available (canonical R2) | Restored; readback `6b52cdf0…` matches; receipt `n1d-04c-canonical-backfill-remaining-write-receipt-2cdf8916.json` | No action. |
| `2cdf8916` | 8 | resume_v1 | production | `COMPLETE_PREPARED_PREVIOUSLY_PRUNED` | Archived and restored | Original prepared bundle available (canonical R2) | Restored; readback `6b52cdf0…` matches; receipt `n1d-04c-canonical-backfill-remaining-write-receipt-2cdf8916.json` | No action. |
| `ac3d6668` | 8 | resume_v1 | preview | `COMPLETE_PREPARED_PREVIOUSLY_PRUNED` | Archived and restored | Original prepared bundle available (canonical R2) | Restored; readback `f67efd9c…` matches; receipt `n1d-04c-canonical-backfill-remaining-write-receipt-ac3d6668.json` | No action. |
| `b1e0ac13` | 8 | charts_v1 | preview | `COMPLETE_PREPARED_PREVIOUSLY_PRUNED` | Archived and restored | Original prepared bundle available (canonical R2) | Restored; readback `2ea2b95b…` matches; receipt `n1d-04c-canonical-backfill-remaining-write-receipt-b1e0ac13.json` | No action. |
| `b7bc98eb` | 8 | charts_v2 | preview | `PRUNED_METADATA_ONLY_IRRECOVERABLE` | Metadata-only | Metadata only; bundle and serving rows unavailable | Not restorable; metadata digests only | No release-level action. |
| `b7bc98eb` | 8 | charts_v2 | production | `PRUNED_METADATA_ONLY_IRRECOVERABLE` | Metadata-only | Metadata only; bundle and serving rows unavailable | Not restorable; metadata digests only | No release-level action. |
| `7a59b8a9` | 9 | resume_v1 | preview | `COMPLETE_PREPARED_PREVIOUSLY_PRUNED` | Archived and restored | Original prepared bundle available (canonical R2) | Restored; readback `de7659e0…` matches; receipt `n1d-04c-canonical-backfill-remaining-write-receipt-7a59b8a9.json` | No action. |
| `923f3c7b` | 9 | resume_v1 | preview | `PRUNED_METADATA_ONLY_IRRECOVERABLE` | Metadata-only | Metadata only; bundle and serving rows unavailable | Not restorable; metadata digests only | No release-level action. |
| `923f3c7b` | 9 | resume_v1 | production | `PRUNED_METADATA_ONLY_IRRECOVERABLE` | Metadata-only | Metadata only; bundle and serving rows unavailable | Not restorable; metadata digests only | No release-level action. |
| `ba909ab9` | 9 | resume_v1 | preview | `PRUNED_METADATA_ONLY_IRRECOVERABLE` | Metadata-only | Metadata only; bundle and serving rows unavailable | Not restorable; metadata digests only | No release-level action. |
| `ba909ab9` | 9 | resume_v1 | production | `PRUNED_METADATA_ONLY_IRRECOVERABLE` | Metadata-only | Metadata only; bundle and serving rows unavailable | Not restorable; metadata digests only | No release-level action. |
| `dfa7cc99` | 9 | resume_v1 | preview | `PRUNED_METADATA_ONLY_IRRECOVERABLE` | Metadata-only | Metadata only; bundle and serving rows unavailable | Not restorable; metadata digests only | No release-level action. |
| `3921681d` | 10 | resume_v1 | preview | `PRUNED_METADATA_ONLY_IRRECOVERABLE` | Metadata-only | Metadata only; bundle and serving rows unavailable | Not restorable; metadata digests only | No release-level action. |
| `3921681d` | 10 | resume_v1 | production | `PRUNED_METADATA_ONLY_IRRECOVERABLE` | Metadata-only | Metadata only; bundle and serving rows unavailable | Not restorable; metadata digests only | No release-level action. |
| `5d50a63e` | 11 | resume_v1 | preview | `PRUNED_METADATA_ONLY_IRRECOVERABLE` | Metadata-only | Metadata only; bundle and serving rows unavailable | Not restorable; metadata digests only | No release-level action. |
| `5d50a63e` | 11 | resume_v1 | production | `PRUNED_METADATA_ONLY_IRRECOVERABLE` | Metadata-only | Metadata only; bundle and serving rows unavailable | Not restorable; metadata digests only | No release-level action. |
| `aca7b33d` | 11 | resume_v1 | preview | `PRUNED_METADATA_ONLY_IRRECOVERABLE` | Metadata-only | Metadata only; bundle and serving rows unavailable | Not restorable; metadata digests only | No release-level action. |
| `d842113f` | 11 | resume_v1 | preview | `PRUNED_METADATA_ONLY_IRRECOVERABLE` | Metadata-only | Metadata only; bundle and serving rows unavailable | Not restorable; metadata digests only | No release-level action. |
| `06917363` | 12 | resume_v1 | preview | `PRUNED_METADATA_ONLY_IRRECOVERABLE` | Metadata-only | Metadata only; bundle and serving rows unavailable | Not restorable; metadata digests only | No release-level action. |
| `06917363` | 12 | resume_v1 | production | `PRUNED_METADATA_ONLY_IRRECOVERABLE` | Metadata-only | Metadata only; bundle and serving rows unavailable | Not restorable; metadata digests only | No release-level action. |
| `0a435fd6` | 12 | resume_v1 | preview | `PRUNED_METADATA_ONLY_IRRECOVERABLE` | Metadata-only | Metadata only; bundle and serving rows unavailable | Not restorable; metadata digests only | No release-level action. |
| `0a435fd6` | 12 | resume_v1 | production | `PRUNED_METADATA_ONLY_IRRECOVERABLE` | Metadata-only | Metadata only; bundle and serving rows unavailable | Not restorable; metadata digests only | No release-level action. |
| `8b2ab3d1` | 13 | resume_v1 | preview | `PRUNED_WITH_CSV_ROW_EXPORT` | CSV export, preserved | Serving rows in local CSV only; prepared bundle unavailable | Not archived; CSV re-hash 52/52 match | Owner decision on a durable CSV copy (separately gated). |
| `8b2ab3d1` | 13 | resume_v1 | production | `PRUNED_WITH_CSV_ROW_EXPORT` | CSV export, preserved | Serving rows in local CSV only; prepared bundle unavailable | Not archived; CSV re-hash 52/52 match | Owner decision on a durable CSV copy (separately gated). |
| `c660d8c8` | 13 | resume_v1 | preview | `PRUNED_WITH_CSV_ROW_EXPORT` | Metadata-only | Metadata only; bundle and serving rows unavailable | Not restorable; metadata digests only | No release-level action. |
| `c660d8c8` | 13 | resume_v1 | production | `PRUNED_WITH_CSV_ROW_EXPORT` | CSV export, preserved | Serving rows in local CSV only; prepared bundle unavailable | Not archived; CSV re-hash 52/52 match | Owner decision on a durable CSV copy (separately gated). |
| `98cfabfd` | 14 | resume_v1 | preview | `NEON_ONLY_MISSING_PREPARED` | CSV export, preserved | Serving rows in local CSV only; prepared bundle unavailable | Not archived; CSV re-hash 52/52 match | Owner decision on a durable CSV copy (separately gated). |
| `98cfabfd` | 14 | resume_v1 | production | `NEON_ONLY_MISSING_PREPARED` | Neon-only, preserved | Serving rows in live Neon only; prepared bundle unavailable | Not archived; live Neon, prune-blocked | Keep the row blocked. |
| `0b05a41b` | 15 | resume_v2 | preview | `COMPLETE_PREPARED_NEON_RETAINED` | Archived and restored | Original prepared bundle available (canonical R2) | Restored; readback `ce4ff5d2…` matches; receipt `n1d-04c-canonical-backfill-remaining-write-receipt-0b05a41b.json` | No action. |
| `49d16064` | 15 | resume_v1 | preview | `NEON_ONLY_MISSING_PREPARED` | Neon-only, preserved | Serving rows in live Neon only; prepared bundle unavailable | Not archived; live Neon, prune-blocked | Keep the row blocked. |
| `49d16064` | 15 | resume_v1 | production | `NEON_ONLY_MISSING_PREPARED` | Neon-only, preserved | Serving rows in live Neon only; prepared bundle unavailable | Not archived; live Neon, prune-blocked | Keep the row blocked. |
| `82cd9df4` | 15 | resume_v1 | preview | `NEON_ONLY_MISSING_PREPARED` | Neon-only, preserved | Serving rows in live Neon only; prepared bundle unavailable | Not archived; live Neon, prune-blocked | Keep the row blocked. |
| `82cd9df4` | 15 | resume_v1 | production | `NEON_ONLY_MISSING_PREPARED` | Neon-only, preserved | Serving rows in live Neon only; prepared bundle unavailable | Not archived; live Neon, prune-blocked | Keep the row blocked. |
| `85c47f75` | 15 | resume_v2 | preview | `COMPLETE_PREPARED_NEON_RETAINED` | Archived and restored | Original prepared bundle available (canonical R2) | Restored; readback `256538df…` matches; receipt `n1d-04b-canonical-backfill-pilot-receipt.json` | No action. |
| `85c47f75` | 15 | resume_v2 | production | `COMPLETE_PREPARED_NEON_RETAINED` | Archived and restored | Original prepared bundle available (canonical R2) | Restored; readback `256538df…` matches; receipt `n1d-04b-canonical-backfill-pilot-receipt.json` | No action. |
| `86927208` | 15 | resume_v2 | none | `COMPLETE_PREPARED_UNRELEASED_LOCAL` | Unreleased, excluded (D3, D9) | Local prepared directory only | Not archived by decision | Keep excluded; note local-only |

### Per-run metadata

Each run's `code_sha`, bundle ID (if any) and surviving digests. Full 64-character values are in the JSON.

| Run | Week | Set | `code_sha` | Bundle | `run_manifest_sha256` | `verification_sha256` | `projection_checks_sha256` |
|---|---:|---|---|---|---|---|---|
| `58b22e1d` | 7 | core_v1 | `5a7196d4` | `3e0325bc` | `77460b9d` | `62905a16` | `8a29de31` |
| `99c518e3` | 7 | charts_v1 | `749ee12c` | - | `c405110f` | `9b5b9ca5` | `77dfcc05` |
| `a45c8f0d` | 7 | core_v1 | `257c4ad3` | `3af2fdfb` | `ff0cd0fc` | `1c8fff5b` | `58b86165` |
| `d0272a48` | 7 | core_v1 | `42a158b8` | `ec7ecced` | `927d0374` | `f0c46de1` | `e667c99c` |
| `12515832` | 8 | resume_v1 | `e94cf35a` | `40c900e3` | `0021c546` | `3c057c67` | `43349ac3` |
| `2cdf8916` | 8 | resume_v1 | `5060aa60` | `45358880` | `be388db7` | `c022429c` | `6b52cdf0` |
| `ac3d6668` | 8 | resume_v1 | `7f49dfd3` | `a3bdd7a4` | `e4dd2ad3` | `8bd3daff` | `f67efd9c` |
| `b1e0ac13` | 8 | charts_v1 | `26d27a05` | `711a8b48` | `624c5a08` | `36564885` | `2ea2b95b` |
| `b7bc98eb` | 8 | charts_v2 | `91463923` | - | `5ea65ffb` | `c186a81f` | `d8d02ae3` |
| `7a59b8a9` | 9 | resume_v1 | `81565333` | `d14055ec` | `7e926bb2` | `a608cc7c` | `de7659e0` |
| `923f3c7b` | 9 | resume_v1 | `84e749ef` | - | `5dcfb5cc` | `cca4b019` | `587a1113` |
| `ba909ab9` | 9 | resume_v1 | `b8399b56` | - | `4dccc812` | `cf2fa605` | `54a08a82` |
| `dfa7cc99` | 9 | resume_v1 | `9ab805ff` | - | `5721fa5a` | `2921af91` | `442c92f8` |
| `3921681d` | 10 | resume_v1 | `50a78c6f` | - | `52bb96a9` | `7d84c5d9` | `f56ba99d` |
| `5d50a63e` | 11 | resume_v1 | `e613add3` | - | `05fc054d` | `f36a431e` | `a4f1b3fa` |
| `aca7b33d` | 11 | resume_v1 | `d6ec7c24` | - | `1d5fef43` | `8f410545` | `3d0f2c12` |
| `d842113f` | 11 | resume_v1 | `41870869` | - | `f1f7f3d5` | `8f1e884d` | `1dfbe4c6` |
| `06917363` | 12 | resume_v1 | `5fb66530` | - | `c4787bbc` | `43638175` | `f213c19e` |
| `0a435fd6` | 12 | resume_v1 | `8145ebe8` | - | `78c96dce` | `a45643ec` | `ec507318` |
| `8b2ab3d1` | 13 | resume_v1 | `5b591724` | - | `2d46d36c` | `21325916` | `bbdeb216` |
| `c660d8c8` | 13 | resume_v1 | `e14cd824` | - | `c72f600a` | `d67b65f2` | `fdbb00c6` |
| `98cfabfd` | 14 | resume_v1 | `6412d5cb` | - | `52c5f9f8` | `ed443a99` | `07cfc7c7` |
| `0b05a41b` | 15 | resume_v2 | `00abec1f` | `7cec5ee5` | `5962f7cc` | `57b5cd0f` | `ce4ff5d2` |
| `49d16064` | 15 | resume_v1 | `0f15b241` | - | `66bcc5e7` | `b64f6390` | `31dbf39c` |
| `82cd9df4` | 15 | resume_v1 | `35b18a36` | - | `411973c6` | `ac20b9ef` | `c76ba473` |
| `85c47f75` | 15 | resume_v2 | `fac3a691` | `791fc9ef` | `609d8872` | `4942ba42` | `256538df` |
| `86927208` | 15 | resume_v2 | `d9224196` | `cd825b42` | `2b4c1f07` | `aaff33ad` | `7b6a75a4` |

## 5. Outstanding preservation risks (ranked)

1. **The CSV export is a single local, gitignored copy.** It holds the only serving rows for 4 bindings. Mitigation requires an owner decision and R2 write access (section 3.3).
2. **Five Neon-only rows depend on Neon and on staying blocked from pruning.** Nothing else holds their serving rows.
3. **Neon-retained rows `85c47f75` and `0b05a41b` have no independent serving snapshot beyond their R2 bundle.** This is acceptable because they are archived and restored.
4. **The unreleased bundle (`86927208`) and the ten local prepared directories are local-only.** The ten are now also in R2; the unreleased one is not.
5. **Scan gaps.** The inventory scan ran without `CFB_MODEL_DATA_ROOT` mounted, so an external data volume was never searched for prepared directories. GitHub Actions artifacts from the weekly workflow (receipts) were not searched, and may expire.

## 6. Additional access needed, for separate review

1. **Read-only Neon:** confirm the 5 blocked rows plus the 3 retained rows still match the 2026-12-20 readbacks.
2. **A mounted `CFB_MODEL_DATA_ROOT`:** search for prepared directories for the Neon-only and metadata-only runs.
3. **Read-only `gh` access:** see whether weekly-workflow artifacts for those runs still exist (retention expiry is a risk).
4. **R2 write access with an owner decision:** the durable CSV copy.

## 7. Step 1.4 readiness

- **Ready:** the release universe is fixed (27 runs, 42 bindings) and every binding's evidence source is known.
- **Needed:** a new contract defining the per-game coverage inventory across predictions, results, lines and grades, covering all sources: the R2 bundles, the CSV export, `prospective_week_records` (migration 0023), published lake files and archived research CSVs under `docs/archive/research/`.
- **Inputs and access:** read-only Neon and lake access for the inventory itself, under that contract.
