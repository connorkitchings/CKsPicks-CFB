# Step 1.4 contract: game-level historical coverage inventory

- **Status:** Approved 2026-12-21 (Codex review, with refinements R1 to R8 below). Phase 0a (preservation tooling and offline tests) is implemented. Phase 0b (the Bucket Lock rule, then the live write) is done on 2026-12-22: the export is preserved in R2. Phase 1 (offline module, CLI and tests) is done on 2026-12-22. **Amendment A1 approved 2026-12-22** (see the section at the end). A1 offline code and the readiness gap closure are done (logs `session_logs/2026-12-22/05-step14-a1-implementation.md`, `session_logs/2026-12-23/01-step14-a1-readiness-gaps.md`; source checklist in `evidence/a1-source-checklist.md`). **Phase 2 (read-only live inventory) and Phase 3 (report and Step 1.5 minimum requirements) are done on 2026-12-23**: [`game-coverage-report.md`](game-coverage-report.md), evidence in `evidence/coverage-inventory-run/`, log `session_logs/2026-12-23/02-step14-phase2-3-live-inventory.md`. No Neon write, pruning, reconstruction, model change, evaluation, scoring, deployment or push has happened. Closure 2026-12-23: `season_type`, 2026 classification (still incomplete) and CFP ingestion added; Actions artifact R2 preservation is specified in [its contract](../2026-12-23/actions-artifact-preservation.md) (offline tooling done, lock rule and write pending the owner).
- **Date:** 2026-12-21
- **Baseline:** local `dev` at `f85bdcc4` (Step 1.3 accepted)
- **Roadmap:** [Phase 1, Step 1.4](../../planning/project-roadmap.md). Step 1.5 (the game-level history ledger) depends on the findings.
- **Inputs:** [disposition register](../2026-12-20/n1d-release-disposition-register.md) (27 runs, 42 bindings; one local CSV export is the only surviving serving rows for 4 bindings).

## Owner decisions (binding)

| ID | Decision |
|---|---|
| E1 | **Season scope.** Per-game forecast coverage covers 2026 only: published, served, replayed and frozen forecasts. For 2015-2019 and 2021-2025 the inventory covers per-game identity, results, retained or retrospective lines, and raw-input availability. Research backtest forecasts are listed per artifact (hash and scope) and marked as reconstructions. 2020 is excluded. 2012-2014 hold only recruiting data and have no game universe. |
| E2 | **Sources held by Phase F.** For the Weeks 9-12 R2 objects (Phase F decision D3) and the Production `season_release_history` read (D5), the inventory performs existence checks only: HEAD or List (existence, size, ETag). It never downloads those objects and never runs the D5 read. For those rows the committed prune exports are the evidence. D3 and D5 stay held. |
| E3 | **CSV preservation target.** A sibling prefix in the archive bucket, `archives/serving-row-exports/v1/`. Original bytes are stored uncompressed, keyed by SHA-256, with a digest manifest. The owner adds a separate prefix-scoped Indefinite Bucket Lock rule. Implementation is a minimal extension of the existing R2 archive store. The live write is separately approved. |
| E4 | **Neon access.** The existing pipeline Keychain wrappers, with server-enforced `default_transaction_read_only=on`, a read-only session and a server read-only assertion before any query (the N1d decision D4 precedent). |

## Approved refinements

| ID | Refinement |
|---|---|
| R1 | **`NOT_VERIFIED` status.** A source that exists or may exist but could not be inspected or confirmed: E2-held keys, an unmounted `CFB_MODEL_DATA_ROOT`, Actions artifacts not downloaded. `MISSING` requires positive evidence of absence: a complete listing or query of an inspectable source that returns nothing. |
| R2 | **One identity, many evidence entries.** There is one canonical game identity per `(season, game_id)`. Under it sit arrays of evidence entries, one per forecast (per model version, run or release), market snapshot, result observation, grade, correction and source, each with its own status, locator and digest. Category statuses are derived summaries and never replace the entries. Nothing is deduplicated across versions. |
| R3 | **Classes A, B and C stay separate flags.** None is implied by another. |
| R4 | **Per-game presence from identity-keyed indicators.** Presence and null indicators are keyed by game identity, for example `SELECT game_id, (home_points IS NOT NULL) AS result_present`, or a parquet null mask joined to `game_id`. Aggregate null counts are used only for reconciliation. Values are never projected. |
| R5 | **Serving-export archive covers all 57 files:** 52 CSVs and 5 auxiliary files (`prune.py` and a `preflight.json` and `after.json` per environment). The 52 CSV digests are original committed digests. The 5 auxiliary digests are baseline digests first established on 2026-12-21, and the manifest records which kind each file has. |
| R6 | **Tooling and offline tests before any live write.** Lock behavior is proven with a create-only probe on a dedicated sentinel, never an overwrite probe. |
| R7 | **Release archive stays backward compatible.** The existing `canonical` and `rehearsal` modes behave exactly as before, and the export prefix is isolated from `season-releases/v1`. |
| R8 | **Recorded** in this contract and in the [decision log](../../decisions/decision_log.md). |

## 1. Scope, authority and non-goals

This contract attaches to roadmap Phase 1, Step 1.4 and creates no competing roadmap. It states, per game, what survives and where, for predictions, results, lines and grades.

Non-goals:

- any model performance evaluation;
- building the ledger (Step 1.5);
- reconstruction of anything;
- pruning;
- any change to V5 or V6.

It preserves all 445 frozen V6 forecasts, the registered research rules and thresholds, Amendment 24 and the held Phase F decisions D1 to D6.

## 2. Phase 0: serving-row export preservation

Phase 0a (tooling, offline) is implemented. Phase 0b (lock rule, then the live write) is done.

**Phase 0b result (2026-12-22).** 60 objects were created under `archives/serving-row-exports/v1/prune-2026-12-13/` (57 blobs, the sentinel, `manifest.json`, `manifest.sha256`), manifest SHA-256 `03587bd58d8faa16ce2511244b072c1a028b32283cb520dda2e0f6536382ed53`. The lock was proven by `409 ObjectLockedByBucketPolicy` before any export data was uploaded. Readback with the reader credentials and a restore into a scratch directory both passed (57 of 57 files byte-equal to the source and the pins). A rerun created 0 objects and verified 60, and the bucket was unchanged. The 162 canonical release objects equal the final N1d snapshot before and after. Evidence: `session_logs/2026-12-22/n1d-08-serving-export-live-preservation.md`.

**Inputs**

- 57 regular files under `artifacts/season/2026/prune-2026-12-13/` (gitignored, local): 52 CSVs (26 under `preview/`, 26 under `production/`) and 5 auxiliary files (`prune.py`, and `preflight.json` and `after.json` per environment).
- Committed CSV digests, sizes and row counts: the inventory report with SHA-256 `d5ff01cbb983a397d12d41b015cd65d2ba36b8893e2aed5135d2fb40507aa00c`.
- Baseline auxiliary digests, first established 2026-12-21: `session_logs/2026-12-21/n1d-05-csv-export-integrity.json` (SHA-256 `ae0208d3…`; the auxiliary files had no committed digest before).

**Layout:** `archives/serving-row-exports/v1/prune-2026-12-13/`

- `blobs/sha256/<digest>`: raw, uncompressed bytes. The largest file is 49.7 MB, under the 64 MiB single-part cap, so there is no multipart upload.
- `manifest.json`: schema `serving_row_export_manifest_v1`, canonical JSON with no write-time timestamp (reruns are byte-identical). Per file: relative path, SHA-256, size, data rows (CSVs only), environment, role, blob key and digest provenance (`committed` or `baseline`). Also the export date, the 2 release IDs per environment, the 4 served binding IDs and the provenance (the 2026-12-13 prune session log and decision-log entry).
- `manifest.sha256`: the manifest's digest, written last. It is the commit marker: an export without it is incomplete.
- `_lock_sentinel.json`: a deterministic sentinel used only for the lock probe.
- Every object is written once with a conditional `PutObject` (`If-None-Match: *`). There is no unconditional write path. A `412` or ambiguous result is resolved by reading the object back and comparing bytes; different bytes are an integrity error.

**Preflight (local, before any remote client exists).** The tool verifies both pin files, enumerates the directory with no-follow filesystem helpers (regular files only), and requires an exact match of the 57-file set against the pins: digest, size and CSV row count. Every file must be at most 64 MiB. A sensitive-content scan covers credential-shaped patterns, absolute local paths and the exact values of secret-bearing environment variables. Any finding blocks the write; the report names file, line and pattern class and never the matched text. Original files are never redacted or modified.

**Write order.** (1) Create the lock sentinel. (2) Probe the lock: a create-only `PutObject(If-None-Match: *)` on the existing sentinel returns `409 ObjectLockedByBucketPolicy` when the prefix is locked and `412` when it is not. If unlocked, stop; only the sentinel exists. (3) Write each unique blob. (4) Write `manifest.json`. (5) Write `manifest.sha256`. Reruns resume from any point.

**Retention.** The owner adds a prefix-scoped Indefinite Bucket Lock rule for `archives/serving-row-exports/v1/` before the live write. The S3 tokens cannot read lock rules, so the sentinel probe proves the lock at runtime. The probe is create-only and can never overwrite an object.

**Separation from release bundles.** There are no bindings and no `bundle_id`. `R2ArchiveConfig` has a third mode, `serving_exports`, which accepts only the export prefix. Release-bundle methods refuse in that mode and the raw-object methods refuse in every other mode, so export objects can never land under `season-releases/v1` and bundle objects can never land under the export prefix. CSV rows are never presented as a bundle. The local copy stays untouched.

**Verification and restore.** A separate reader (`CFB_R2_ARCHIVE_READ_*`, checked with `validate_reader_writer_pair()`) re-downloads every blob, re-hashes it against the manifest and the pin files, and requires the exact expected key set. A restore routine rebuilds the tree at the original relative paths in an empty directory and checks it against the manifest.

**Code:** `src/cks_picks_cfb/season/archive/serving_exports.py`, an extension of `r2_store.py`, and `scripts/ops/preserve_serving_exports.py` (`--dry-run` by default, `--confirm-serving-export-write`, `--verify-only`). Tests: `tests/test_season_archive_serving_exports.py`.

**Gates, in order:** the owner's lock rule, owner write authorization for the live run, the write, readback.

## 3. Game universe

- **2026:** the regular season, Weeks 0-15, from the `schedule` dataset pinned in the revision manifest of the archived bundle `85c47f75` (the latest prepared release). The CFP slate is a separate population, taken from `web/src/data/cfp-2026.json` and its pins.
- **2015-2025:** the CFBD `games` captures in the lake (`raw/games/year=YYYY`, plus the Bronze capture digests), filtered by the same FBS scope rule the season engine and research already apply. The implementation must cite the exact existing function and must not invent a new rule.
- **Universe decision (Phase 1, owner-approved 2026-12-22).** The universe is every FBS-involved game, produced by `normalize_fbs_involved_games` (`src/cks_picks_cfb/data/silver/builders.py:200`). Each identity carries its `population`: `fbs_fbs` or `fbs_fcs`. The season engine's subset (FBS versus FBS only, `forecast/live_sources.py:436`) is a filter on `population`, not a separate rule. Every matrix and summary is reported for all games and separately per population.
- **Universe table:** one record per `(season, week, game_id)` carrying stable team IDs through `contracts/teams.py`, home and away, `neutral_site`, kickoff, and schedule-revision history (the game's presence, week and orientation across the schedule dataset versions in `catalog.dataset_versions` and the release pins).

## 4. Source catalog

| Source | Access | Seasons |
|---|---|---|
| Lake Bronze and Silver (`games`, `game_outcomes`, `market_quotes`, `betting_lines`, `source_reconciliation`, `byplay`, `drives`, `teams`, `venues`) | R2 lake read-only; Neon `catalog.*` read-only | All |
| Canonical archive bundles (10): `schedule`, `predictions`, `finals` and `grades` parquet, revision and model manifests | `CFB_R2_ARCHIVE_READ_*` | 2026 |
| Neon release tables (`season_release_*`, `season_release_history`), 8 live rows | Read-only, both branches | 2026 |
| Neon legacy tables (`prediction_runs`, `predictions`, `games`, `game_results`, `prediction_grades`, `market_quotes`, `market_snapshots`, `ops.activation_history`) | Read-only | 2026 |
| `prospective_week_records` plus freeze receipts (`freeze_receipt_uri` and its SHA-256) | Neon read-only; R2 HEAD or GET of the receipt only | 2026 |
| Committed prune JSON exports (2026-11-15, 2026-12-07) | Git | 2026 |
| CSV export, 2026-12-13 | Local, read-only | 2026 |
| Archived research CSVs (`docs/archive/research/2026-09-28-*`), local `artifacts/{preview,production,rebuild,research,backups}`, and `CFB_MODEL_DATA_ROOT` if mounted | Local, read-only | All |
| GitHub Actions weekly-workflow artifacts (receipts) | `gh` read-only, metadata only | 2026 |
| Phase F-held keys (D3, D5) | HEAD or List only (E2) | 2026 |

## 5. Per-game fields and evidence classes

**Coverage categories:** identity, forecast, market, result and grading, reproducibility.

**Evidence-entry model (R2).** A game has one identity. Each forecast, market snapshot, result observation, grade, correction and source is a separate evidence entry under it, with its own status, locator and digest. A category status is a derived summary of its entries and never replaces them.

**Each evidence entry has exactly one status:**

- `ORIGINAL_PUBLISHED`
- `VERIFIED_EQUIVALENT_COPY` (digest-matched)
- `RECONSTRUCTED`
- `RAW_INPUTS_ONLY`
- `MISSING`: positive evidence of absence only (a complete listing or query of an inspectable source that returns nothing).
- `NOT_VERIFIED`: the source exists or may exist but could not be inspected or confirmed (E2-held keys, an unmounted `CFB_MODEL_DATA_ROOT`, Actions artifacts not downloaded).
- `NOT_APPLICABLE`, with a reason. Example: no win-probability column exists in any schema, so it is either derivable from `predicted_spread_std_dev` or marked not applicable. Forecasts for 2015-2025 are not applicable to class A or C.

**Each entry also carries** the source locator, digest, `model_id` or version, `run_id` or `release_id`, creation and cutoff timestamps, and for lines the provider, capture time and a `retained_prekickoff`, `cfbd_retrospective` or `provenance_unverified` tag (A1 item 7).

**Separate flags (R3).** None is implied by another.

- `publication_evidence` (class A).
- `pit_reconstruction_capability` (class B): every pinned revision and model artifact is present by digest, and a legal cutoff exists.
- `prospective_freeze` (class C).

**Tier alignment** with `scripts/research/phase_f_served_parity.py`:

| Phase F tier | Status |
|---|---|
| `tier1_direct_production_rows` | `ORIGINAL_PUBLISHED` |
| `tier2_digest_verified_equivalent` | `VERIFIED_EQUIVALENT_COPY` |
| `tier3_reconstructed_verified` | `RECONSTRUCTED` |

## 6. Outcome-blind safeguards

These reuse the `ALLOWED_COLUMNS` and `ForbiddenReadError` pattern from `phase_f_served_parity.py`.

- **Outcome-bearing, never projected as values:** `home_points`, `away_points`, `spread_result`, `total_result`, `result`, `profit_units`; `finals.parquet`, `grades.parquet` and the `game_outcomes` silver dataset; the CSV tables `game_results` and `prediction_grades`.
- **Only these may be emitted for those columns:** `IS NOT NULL` flags, counts, completion state, and SHA-256 digests over canonical bytes.
- **Per-game presence (R4)** comes from identity-keyed indicators, for example `SELECT game_id, (home_points IS NOT NULL) AS result_present`, or a parquet null mask joined to `game_id`. Values are never projected.
- Aggregate counts (`count(*) FILTER (WHERE col IS NOT NULL)`, parquet footer null counts) are used only to reconcile the per-game indicators.
- Reports contain no scores, results, records, win-loss counts or error statistics.
- An output scanner fails the run if any forbidden column name or value pattern appears in the emitted JSON.

## 7. Conflicts and vulnerabilities to detect

- duplicate `(season, game_id)` records;
- divergent forecasts for the same game across releases or legacy runs, compared by digest, never by value delta. Digest mismatch alone is never divergence: A1 item 9 classifies each mismatch as `divergent_forecast`, `precision_explained` or `precision_unresolved`;
- orientation flips between schedule versions;
- universe games missing from every forecast source;
- incomplete market coverage per target;
- records held only in Neon, only locally, or only in an expiring Actions artifact.

## 8. Outputs

- **Machine-readable:** `docs/plans/<date>/evidence/game-coverage-inventory.json`, schema `game_coverage_inventory_v1`: one identity record per game with arrays of evidence entries and derived per-category statuses; count-only summary matrices (season by week by category, model version by category, storage source by category); conflict and vulnerability lists; source digests.
- **Human-readable:** `docs/plans/<date>/game-coverage-report.md`: coverage matrices, gaps, ranked vulnerabilities and the minimum Step 1.5 requirements derived from the findings.
- **Narrative:** a session log.

Example record (illustrative values only; no outcomes):

```json
{
  "schema": "game_coverage_inventory_v1",
  "identity": {
    "season": 2026,
    "week": 9,
    "game_id": 0,
    "universe_source": "schedule@85c47f75",
    "home_team_id": "<stable id>",
    "away_team_id": "<stable id>",
    "neutral_site": false,
    "kickoff": "<ISO timestamp>",
    "schedule_revisions": [{"version": "<dataset version>", "week": 9, "orientation": "as_published"}]
  },
  "forecasts": [
    {"status": "VERIFIED_EQUIVALENT_COPY", "model_id": "<model>", "release_id": "<release>",
     "locator": "<source locator>", "sha256": "<digest>",
     "created_at": "<ISO timestamp>", "cutoff_at": "<ISO timestamp>"},
    {"status": "NOT_VERIFIED", "model_id": "<model>", "release_id": "<held release>",
     "locator": "<E2-held key>", "reason": "existence check only"}
  ],
  "markets": [
    {"status": "RAW_INPUTS_ONLY", "provider": "<provider>",
     "captured_at": "<ISO timestamp>", "line_tag": "cfbd_retrospective", "locator": "<source locator>"}
  ],
  "results": [
    {"status": "ORIGINAL_PUBLISHED", "result_present": true, "locator": "<source locator>",
     "sha256": "<digest over canonical bytes>"}
  ],
  "grades": [
    {"status": "ORIGINAL_PUBLISHED", "grade_present": true, "release_id": "<release>",
     "locator": "<source locator>", "sha256": "<digest over canonical bytes>"}
  ],
  "corrections": [],
  "category_summary": {"forecast": "VERIFIED_EQUIVALENT_COPY", "market": "RAW_INPUTS_ONLY",
                       "result_and_grading": "ORIGINAL_PUBLISHED", "reproducibility": "RECONSTRUCTED"},
  "publication_evidence": true,
  "pit_reconstruction_capability": false,
  "prospective_freeze": false
}
```

Matrix schema:

```json
{
  "matrix": "season_week_category",
  "axes": ["season", "week", "category"],
  "cells": [{"season": 2026, "week": 9, "category": "forecast",
             "counts": {"ORIGINAL_PUBLISHED": 0, "VERIFIED_EQUIVALENT_COPY": 0,
                        "RECONSTRUCTED": 0, "RAW_INPUTS_ONLY": 0,
                        "MISSING": 0, "NOT_VERIFIED": 0, "NOT_APPLICABLE": 0},
             "universe_total": 0}]
}
```

Each cell's counts sum to `universe_total`, and the universe totals reconcile across all three matrices.

## 9. Implementation

Reuse existing code and add only what is missing. A new module `src/cks_picks_cfb/season/archive/coverage.py` and CLI `scripts/ops/inventory_game_coverage.py` follow the existing patterns:

- `inventory.py`: `collect_neon_release_inventory`, `collect_prune_export_inventory`, `collect_local_prepared_inventory`;
- `R2ArchiveStoreReader`;
- `cks_picks_cfb.data.lake.read_dataset` and `DatasetRef`;
- `season.release.verify_release_readback`.

**Phase 1 module split.**

- `coverage.py`: pure model, derivation, conflicts, matrices and the outcome-blind scanner. No I/O.
- `coverage_sources.py`: the only I/O boundary. Source adapters return evidence entries plus a `SourceInspection`. Parquet is read through a hash-verified reader that projects only allowlisted identity columns. Outcome availability comes from an isolated null-mask function that returns only `game_id -> bool`. SQL is built from table and column allowlists, and outcome columns appear only as `IS NOT NULL` flags.
- `scripts/ops/inventory_game_coverage.py`: `--offline-config PATH`, `--out-dir`, and the gated `--confirm-read-only-live`. The live path is refused unless the flag is passed and `CKS_CREDENTIAL_SCOPE=inventory-read` is active. In Phase 1 it runs only against a fake R2 and a disposable PostgreSQL.

**Derivation rules fixed in Phase 1.**

- A complete inspection of one source establishes absence for that source only. Global `MISSING` needs a complete inspection of every applicable source for that category and season. Otherwise the status is `NOT_VERIFIED` with an explanation naming the uninspected sources.
- The season-by-week matrix counts each game once (unique games). The model-version and storage matrices are independent overlapping-group matrices: a game counts once in each group where it has any entry, the group status is the best status within that group, and the highest-priority entry never conceals another group's evidence. Overlap totals are reported next to the unique-game total.
- A different full-row digest is not a conflict. Forecasts are compared inside a group sharing model, cutoff, market snapshot and orientation; a differing prediction digest inside one group is `divergent_forecast`. Differences across model versions, cutoffs, market snapshots or orientation are `legitimate_differences`.

Offline tests use a fake R2, a disposable PostgreSQL, and synthetic outcome columns that prove the guards refuse.

## 10. Access requirements

Read access (Phase 2). Every Phase 2 command runs through `scripts/ops/run_scoped.py --scope inventory-read`, so the process starts with a restricted environment and `PYTHON_DOTENV_DISABLED=1`. Without it, importing the project package loads every credential in the main checkout's `.env`. The archive reader also needs List and Get on `archives/serving-row-exports/v1/`.


| Purpose | Credential | Allowed operations |
|---|---|---|
| Neon Preview and Production | `scripts/ops/with_preview_env.sh`, `with_production_pipeline_env.sh` (E4) | `SELECT` only, under `default_transaction_read_only=on` and `conn.read_only=True`; allowlisted tables and columns; outcome columns only as null counts |
| Archive bucket | `CFB_R2_ARCHIVE_READ_*` | `HeadObject`, `GetObject`, `ListObjectsV2` on `archives/season-releases/v1/` |
| Lake buckets (Preview `CFB_R2_PREVIEW_*`, Production `CFB_R2_*`) | A new owner-issued R2 token, "Object Read only", scoped to the two lake buckets (recommended), or existing tokens used read-only in code | `HeadObject`, `GetObject`, `ListObjectsV2`; HEAD and List only for the E2 keys |
| GitHub Actions | `gh` read-only | List artifacts and metadata for `weekly-season-update.yml`; no download unless separately approved |
| External data volume | `CFB_MODEL_DATA_ROOT` mounted read-only | Read-only scan |

Preservation writes (separate gate, Phase 0):

| Purpose | Credential | Allowed operations |
|---|---|---|
| Serving-row export preservation | `CFB_R2_ARCHIVE_WRITE_*` (Object Read & Write, this bucket only) plus the new prefix lock rule; `CFB_R2_ARCHIVE_READ_*` (Object Read only) for readback | Conditional `PutObject` (create-only) under `archives/serving-row-exports/v1/` only |

## 11. Phases and gates

Each gate is separately authorized.

1. **Phase 0a (done, offline):** preservation tooling and offline tests. No Cloudflare, R2 or Neon access.
   **Phase 0b (done 2026-12-22):** the owner added the `archives/serving-row-exports/v1/` Bucket Lock rule and authorized the live write. The sentinel probe returned `409`, the write, readback, restore and idempotent rerun all passed.
2. **Phase 1 (done 2026-12-22):** offline module, CLI and tests (no access), plus the credential-scope prerequisite. Session log `session_logs/2026-12-22/01-step14-phase1-coverage-tooling.md`.
3. **Credential provisioning gate (A1, before Phase 2):** the A1 code is implemented and tested offline, then work stops. The owner issues the read-only lake token and stores it locally (A1.4 item 3). `--preflight` must pass before any live read.
4. **Phase 2:** read-only live inventory, after owner authorization of the read access in section 10 as amended by A1.
5. **Phase 3:** the report and the Step 1.5 minimum requirements.

## 12. Acceptance criteria and validation

- Every universe game has exactly one identity record.
- Every evidence entry has exactly one status, and category statuses are derived from entries.
- Presence indicators are keyed by game identity; aggregate counts only reconcile.
- The matrices reconcile to the universe totals.
- Every digest traces to a source.
- The outcome-blind scanner passes.
- No writes: Neon size and history are unchanged, and archive orphan audits are unchanged.
- Phase 0a: the offline tests pass, the dry run matches all 57 files to their pins, and the original export is byte-unchanged.
- Gates: `make check`, `mkdocs build --strict`, and a secret and path scan.

## 13. Questions the inventory must answer for Step 1.5

The contract lists questions, not answers:

- Which games have an immutable original?
- Which have only equivalent copies?
- Which need append-only results and corrections?
- Which lines are retained pre-kickoff versus CFBD retrospective?
- Which records exist in only one place (Neon, local disk, or an expiring Actions artifact)?
- Which universe games have no forecast in any source?

## Amendment A1 (approved 2026-12-22)

A read-only readiness review of `dev` at `eedfe8f9` found that Phase 2 cannot run as approved in Section 10. The owner approved this amendment with the refinements below. A1 changes a security boundary (a new read-only lake credential in the `inventory-read` scope), so implementation happens in a fresh `implement-plan` session, not in the planning session. Where A1 conflicts with Sections 3 to 11, A1 governs. Season boundaries stay as approved (2015-2019 and 2021-2026; 2020 excluded).

### A1.1 Readiness findings (verified in code and environment)

| # | Finding | Effect |
|---|---|---|
| F1 | The `inventory-read` scope (`src/cks_picks_cfb/ops/credential_scope.py`) carries only `CFB_R2_ARCHIVE_READ_*` and the inherited `PREVIEW_DATABASE_URL` and `DATABASE_URL`. No scope carries lake credentials. | No lake read is possible through `run_scoped.py`. |
| F2 | `scripts/ops/inventory_game_coverage.py` reads lake datasets only from local files named by `--offline-config` (`_LocalLake`). Nothing resolves refs from `catalog.dataset_versions` or reads R2. | The 2015-2025 universe cannot be built, and lake markets and results are unavailable for every season. |
| F3 | `make_held_key_client()` returns `None`. | The 30 D3 held keys (`docs/plans/2026-12-21/evidence/rebuild-inventory-2026-12-21.json`) are never HEAD-checked. |
| F4 | `with_preview_env.sh` sets `DATABASE_URL` to the Preview migrator URL, and the CLI treats `DATABASE_URL` as Production. | A Preview migrator connection could be labeled Production. |
| F5 | Class B (`coverage.py`, near line 526) is claimed from manifest presence without checking the lake objects the manifests pin. | Overclaim against the class B definition in Section 5. |
| F6 | `neon_prospective_adapter` never fetches the freeze receipt. | Class C is never claimable. |
| F7 | `LAKE_MARKET_TAGS` tags every `market_quotes` row `retained_prekickoff`, but Silver `market_quotes` holds CFBD and The Odds API rows. | Line provenance is misclassified. |
| F8 | The `betting_lines` total column is `over_under`. If neither `total` nor `over_under` exists, totals vanish silently. | Silent false gap. |
| F9 | Prediction digests round to 6 decimals, and archive standard deviations derive from `sqrt(variance)`. | Possible false `divergent_forecast`. |
| F10 | `CFB_MODEL_DATA_ROOT` (external drive) is unmounted and has no scanner. Actions artifacts are not listed. | Both are `NOT_VERIFIED`. |
| F11 | Keychain items exist for the Preview pipeline, Preview migrator and Production pipeline URLs. `gh` is authenticated (the token is write-capable and used read-only by command discipline). | Neon and Actions metadata are reachable. |
| F12 | D3 objects carry scoring. E2 permits HEAD or List only. D5 (`season_release_history` on Production) stays held and no adapter reads it. | Held-key GET refusal must be structural. |

### A1.2 Binding items

1. **Credential scope.** `inventory-read` allowlists exactly `CFB_R2_LAKE_READ_ACCOUNT_ID`, `CFB_R2_LAKE_READ_ACCESS_KEY` and `CFB_R2_LAKE_READ_SECRET_KEY`, plus the bucket-name variables `CFB_R2_BUCKET`, `CFB_R2_PREVIEW_BUCKET` and `CFB_R2_SOURCE_BUCKET` (by exact name, not prefix). Existing read/write lake tokens never enter any scope. `live_forbidden_secrets()` adds the three lake values.
2. **Lake reader.** No write methods. Operations: HEAD, List, bounded GET, and streamed SHA-256 (never decoded). It refuses any bucket outside the three lake buckets. GET refusal for held objects is enforced in one choke point used by every GET path (dataset reads, pin hashing, receipt retrieval). The deny set loads from the rebuild inventory, re-hashed against its pinned SHA-256 at load. A missing, unreadable or mismatched deny-set file refuses all lake GETs. URIs are parsed strictly: malformed, relative-escape, scheme-ambiguous or bucket-ambiguous URIs are refused with reason codes.
3. **Catalog resolution.** Lake refs come from an allowlisted read-only query of `catalog.dataset_versions` per branch, mapped to that branch's lake bucket (mapping verified at preflight). Unresolvable refs and HEAD failures are `NOT_VERIFIED` with a reason. `MISSING` needs a complete catalog query and a complete bucket listing that are both empty.
4. **Neon identity.** Before any query, assert `current_user` is `cks_preview_pipeline` (Preview) or `cks_prod_pipeline` (Production), server read-only is on, and `conn.read_only=True`. Launch order is fixed: Preview wrapper outside, Production pipeline wrapper inside.
5. **Class B** requires complete digest verification (streamed hash) of every required revision and model artifact, including every lake dataset pinned by the revision manifest, and a valid legal cutoff (the release's registered forecast cutoff, present and not after the forecast's creation). Any held, absent or mismatched pin makes class B false with an explanation.
6. **Class C** requires a freeze receipt fetched through the reader (not held, allowed bucket), SHA-256 equal to `freeze_receipt_sha256`, and receipt content associated with the same run, game and freeze (run ID, week and game membership, frozen-at) as the forecast entry. Classes A, B and C stay independently derived.
7. **Market provenance.** Tag per row from source (capture provider: `the_odds_api` or `cfbd`), capture time, kickoff and the applicable snapshot policy. `retained_prekickoff` only with a source capture time before kickoff under a retained-snapshot policy. `cfbd_retrospective` only for CFBD-sourced lines established as retrospective (all `betting_lines`, and CFBD `market_quotes` captured after kickoff). The new tag `provenance_unverified` covers missing or unparseable timestamps, unknown source, and post-kickoff non-CFBD captures. Counts per tag are reported.
8. **Total column.** A market dataset with neither `total` nor `over_under` raises `market_total_column_missing`.
9. **Forecast precision.** Original 6-decimal digests are preserved. A digest mismatch alone never establishes substantive divergence. Within a comparison group, a differing digest is classified in this order:
   - `divergent_forecast`: only when demonstrably different forecasts are established by identity evidence, not by digest. Examples: different `model_id` or run lineage recorded for the same entry, or values that differ by more than any documented serialization effect (the served column's rounding, CSV formatting, the variance-to-SD transformation) can produce.
   - `precision_explained`: documented evidence from the actual serialization path explains the difference, with the evidence reference recorded.
   - `precision_unresolved`: neither is established. These are listed separately, never merged into `divergent_forecast` or into legitimate differences, and make no claim of divergence or equivalence.
   - There is no automatic two-decimal rule.
10. **Source completeness.** Before live execution, the implementation session produces a committed source-by-source checklist against Sections 3 and 4 (preliminary status in A1.3), each row marked supported, partial, unsupported or uninspected, with the per-game status consequence. The FBS-involved universe rule (`normalize_fbs_involved_games`) is unchanged. The universe is never narrowed because a source is unavailable, and identities are never fabricated. An unreadable universe source makes that season's identities `NOT_VERIFIED`, recorded explicitly with a reason. Each such season is flagged `universe_incomplete` in the inventory and the report, and no claim of complete universe reconciliation (Section 12, "matrices reconcile to the universe totals") is made for it. Games from an unavailable source are never silently excluded from completeness claims: totals state which seasons are verified, which are `NOT_VERIFIED`, and why.
11. **Evidence storage.** Before the live run, estimate output size with a synthetic universe of realistic scale. If large, emit deterministic partitions (by season) plus a digest manifest. Never commit raw exports, local paths, credentials or unnecessarily large files. No new remote storage writes without separate authorization.
12. **Validation.** Take before and after snapshots of the archive bucket, every lake key read, and per-branch `pg_database_size` and `pg_stat_user_tables` write counters. Investigate and report discrepancies. Database size and counters are supporting evidence only; server-enforced read-only access is the primary safeguard. Reproducibility compares deterministic inventory content separately from execution-specific timestamps and receipts.
13. **Actions artifacts.** Metadata only via `gh api` (name, size, created, expires, expired) for `weekly-season-update.yml`. No download. Per-game status stays `NOT_VERIFIED`.

### A1.3 Preliminary source checklist (confirmed in the implementation session)

| Source (Sections 3, 4) | Current support |
|---|---|
| Archive bundles (10) and schedule universe for 2026 | supported |
| CFP population (`web/src/data/cfp-2026.json` and pins) | unsupported |
| Lake Bronze captures (`raw/games/year=YYYY` and capture digests) | unsupported |
| Silver `games`, `market_quotes`, `betting_lines` | partial (local files only) |
| Silver `game_outcomes`, `source_reconciliation`, `byplay`, `drives`, `teams`, `venues` | unsupported |
| `catalog.dataset_versions` schedule-revision history | unsupported |
| Neon release tables (excluding `season_release_history`, D5 held) | supported |
| Neon legacy tables, `ops.activation_history` | partial (coverage of each table to confirm) |
| `prospective_week_records` and freeze receipts | partial (receipt not fetched) |
| Committed prune JSON exports | digests only, no per-game rows |
| CSV export 2026-12-13 | supported (local, archived) |
| Archived research CSVs, local `artifacts/{preview,production,rebuild,research,backups}` | unsupported |
| `CFB_MODEL_DATA_ROOT` | uninspected (unmounted; owner chose `NOT_VERIFIED`) |
| Actions artifacts | unsupported (A1 item 13) |
| E2 held keys | partial (HEAD client absent) |

### A1.4 Implementation-session scope

1. **Offline.** A1 code changes delegated by file ownership: credential scope, `coverage_sources.py`, `coverage.py`, and the CLI with a `--preflight` mode. Tests cover held-key refusal across all GET paths, malformed and ambiguous URIs, a missing or tampered deny set, digest mismatches, provenance tags, the three precision classes, `universe_incomplete` flagging, and independent class flags. Then focused checks, the coverage and credential suites, and the PostgreSQL suite.
2. **Committed source checklist** and the synthetic size estimate.
3. **Stop at the credential provisioning gate** (Section 11, gate 3). The owner creates an Account token in Cloudflare (R2, Manage API tokens) with permission "Object Read only", applied to the specific lake buckets only, then adds the three `CFB_R2_LAKE_READ_*` values to the local `.env`. The owner never pastes credential values into chat; confirmation is by a token-summary screenshot with secrets hidden.
4. **After the gate:** `--preflight`, before-snapshots, the Phase 2 run, a rerun, after-snapshots, Section 8 and 12 validation, the Phase 3 report answering every Section 13 question with verified and unresolved results separated, docs, `make check`, `uv run mkdocs build --strict`, and a local commit on `dev`.

**Implementation notes (non-material, 2026-12-22):** the lake reader lives in `src/cks_picks_cfb/season/archive/coverage_lake.py`. Several bucket variables may name the same bucket; the authorized set is the set of their values. The deny set stores bare held keys and matches them in every authorized bucket (conservative). The freeze receipt format was located in `b1e0931f^:src/cks_picks_cfb/ops/prospective_records.py`: ordinary receipts are `v5_prospective_freeze_receipt_v1` with a canonical `manifest_sha256` checksum, and the Week 5 `v5_legacy_freeze_attestation_v1` is a retrospective attestation that never yields class C. Class C game membership comes from the receipt-bound prediction artifact (SHA-256 verified, only the `game_id` column read), and the bound forecast manifest is checked against the registered run and model identities; any unresolved association stays `NOT_VERIFIED`. Market lines are tagged from `catalog.source_captures` (capture provider and real fetch time): `retained_prekickoff` requires state `registered` and both the row time and the capture fetch time strictly before kickoff, under the registered-capture policy (`docs/modeling/record_methodology.md#market-precedence-and-settlement`); historical backfills fetched after kickoff become `provenance_unverified`. Every lake read does a HEAD before the GET and after the read; a difference raises `lake_object_changed_during_read`, and objects first seen at read time are `verified_at_read` in the snapshot diff. The CLI snapshots the archive prefixes `season-releases/v1` and `serving-row-exports/v1` before and after the run (`archive-snapshot-diff.json`). A detected lake or archive change, or incomplete required verification, makes the run unsuccessful (nonzero exit, diagnostics retained, no validation claimed).

**Implementation log:** `session_logs/2026-12-22/05-step14-a1-implementation.md`. **Commit policy:** local commits on `dev`, no push. **Planning log:** `session_logs/2026-12-22/04-step14-a1-readiness-and-amendment.md`.

**Phase 2 and 3 result (2026-12-23):** two live read-only runs produced byte-identical inventories; lake and archive snapshots were clean and Neon size and write counters were unchanged. See the report for the Section 13 answers and the Step 1.5 minimum requirements.

**Correction (2026-12-23):** the first run's universe was FBS-vs-FBS only (Silver `games` already drops FBS-vs-FCS), so its universe claims are superseded by [`game-coverage-report-fbs-involved.md`](game-coverage-report-fbs-involved.md). Live mode now reads the registered `fbs_involved_games` dataset; games without a confirmed population are `unresolved`; the 2026 CFP population is not ingested and is flagged unverified. The expiring Actions artifacts were preserved locally with verified digests.
