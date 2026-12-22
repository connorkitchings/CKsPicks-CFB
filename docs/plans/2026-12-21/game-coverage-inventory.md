# Step 1.4 contract: game-level historical coverage inventory

- **Status:** Proposed (owner review pending). Planning only: no live Neon or R2 access, no backup writes, no pruning, reconstruction, model change, evaluation, scoring, deployment or push.
- **Date:** 2026-12-21
- **Baseline:** local `dev` at `f85bdcc4` (Step 1.3 accepted)
- **Roadmap:** [Phase 1, Step 1.4](../../planning/project-roadmap.md). Step 1.5 (the game-level history ledger) depends on the findings.
- **Inputs:** [disposition register](../2026-12-20/n1d-release-disposition-register.md) (27 runs, 42 bindings; one local CSV export is the only surviving serving rows for 4 bindings).

## Owner decisions (proposed, binding on approval)

| ID | Decision |
|---|---|
| E1 | **Season scope.** Per-game forecast coverage covers 2026 only: published, served, replayed and frozen forecasts. For 2015-2019 and 2021-2025 the inventory covers per-game identity, results, retained or retrospective lines, and raw-input availability. Research backtest forecasts are listed per artifact (hash and scope) and marked as reconstructions. 2020 is excluded. 2012-2014 hold only recruiting data and have no game universe. |
| E2 | **Sources held by Phase F.** For the Weeks 9-12 R2 objects (Phase F decision D3) and the Production `season_release_history` read (D5), the inventory performs existence checks only: HEAD or List (existence, size, ETag). It never downloads those objects and never runs the D5 read. For those rows the committed prune exports are the evidence. D3 and D5 stay held. |
| E3 | **CSV preservation target.** A sibling prefix in the archive bucket, `archives/serving-row-exports/v1/`. Original bytes are stored uncompressed, keyed by SHA-256, with a digest manifest. The owner adds a separate prefix-scoped Indefinite Bucket Lock rule. Implementation is a minimal extension of the existing R2 archive store. The live write is separately approved. |
| E4 | **Neon access.** The existing pipeline Keychain wrappers, with server-enforced `default_transaction_read_only=on`, a read-only session and a server read-only assertion before any query (the N1d decision D4 precedent). |

## 1. Scope, authority and non-goals

This contract attaches to roadmap Phase 1, Step 1.4 and creates no competing roadmap. It states, per game, what survives and where, for predictions, results, lines and grades.

Non-goals:

- any model performance evaluation;
- building the ledger (Step 1.5);
- reconstruction of anything;
- pruning;
- any change to V5 or V6.

It preserves all 445 frozen V6 forecasts, the registered research rules and thresholds, Amendment 24 and the held Phase F decisions D1 to D6.

## 2. Phase 0: CSV export preservation design

This is the priority task. It is design only; the write is a separate gate.

**Inputs**

- The 52 CSVs plus `prune.py`, `preflight.json` and `after.json` under `artifacts/season/2026/prune-2026-12-13/` (gitignored, local).
- The committed digests in the inventory with SHA-256 `d5ff01cbb983a397d12d41b015cd65d2ba36b8893e2aed5135d2fb40507aa00c`.
- The 2026-12-21 re-hash `session_logs/2026-12-21/n1d-05-csv-export-integrity.json`.

**Layout:** `archives/serving-row-exports/v1/prune-2026-12-13/`

- `blobs/sha256/<digest>`: raw, uncompressed bytes. The largest file is 49.7 MB, under the existing 64 MiB single-part cap, so there is no multipart upload.
- `manifest.json`: each original relative path, SHA-256, size, data rows, environment, the 2 release IDs per environment, export date, provenance (the 2026-12-13 prune session log and decision-log entry) and the four binding IDs it serves.
- `manifest.sha256`: the manifest's digest.
- Objects are written once, with conditional PutObject (`If-None-Match: *`).

**Retention.** The owner adds a prefix-scoped Indefinite Bucket Lock rule for `archives/serving-row-exports/v1/` before the first write. The S3 tokens cannot read lock rules, so lock behavior is proven at runtime with an expected `409` on an overwrite probe, the same pattern as N1d Phase 2.

**Separation from release bundles.** There are no bindings and no `bundle_id`. Nothing is written under `season-releases/v1`. CSV rows are never presented as a bundle. The local copy stays untouched.

**Verification.** An independent reader re-downloads every object and re-hashes it against the manifest and the committed digests. The result is a receipt committed under `session_logs/`.

**Code (later implementation).** A minimal `R2ArchiveConfig` extension in `src/cks_picks_cfb/season/archive/r2_store.py` adds a third allowed exact prefix, for example `mode="serving_exports"`. It reuses unchanged: the reader and writer split (`CFB_R2_ARCHIVE_READ_*`, `CFB_R2_ARCHIVE_WRITE_*`), `validate_reader_writer_pair()`, the lake-bucket denylist, the retry policy and ambiguous-write resolution.

**Gates, in order:** the owner's lock rule, owner write authorization, the write, readback.

## 3. Game universe

- **2026:** the regular season, Weeks 0-15, from the `schedule` dataset pinned in the revision manifest of the archived bundle `85c47f75` (the latest prepared release). The CFP slate is a separate population, taken from `web/src/data/cfp-2026.json` and its pins.
- **2015-2025:** the CFBD `games` captures in the lake (`raw/games/year=YYYY`, plus the Bronze capture digests), filtered by the same FBS scope rule the season engine and research already apply. The implementation must cite the exact existing function and must not invent a new rule.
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

**Each field has exactly one status:**

- `ORIGINAL_PUBLISHED`
- `VERIFIED_EQUIVALENT_COPY` (digest-matched)
- `RECONSTRUCTED`
- `RAW_INPUTS_ONLY`
- `MISSING`
- `NOT_APPLICABLE`, with a reason. Example: no win-probability column exists in any schema, so it is either derivable from `predicted_spread_std_dev` or marked not applicable. Forecasts for 2015-2025 are not applicable to class A or C.

**Each record also carries** the source locator, digest, `model_id` or version, `run_id` or `release_id`, creation and cutoff timestamps, and for lines the provider, capture time and a `retained_prekickoff` or `cfbd_retrospective` tag.

**Separate flags**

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
- SQL uses `count(*) FILTER (WHERE col IS NOT NULL)`. Parquet reads use footer null counts or projected null masks.
- Reports contain no scores, results, records, win-loss counts or error statistics.
- An output scanner fails the run if any forbidden column name or value pattern appears in the emitted JSON.

## 7. Conflicts and vulnerabilities to detect

- duplicate `(season, game_id)` records;
- divergent forecasts for the same game across releases or legacy runs, compared by digest, never by value delta;
- orientation flips between schedule versions;
- universe games missing from every forecast source;
- incomplete market coverage per target;
- records held only in Neon, only locally, or only in an expiring Actions artifact.

## 8. Outputs

- **Machine-readable:** `docs/plans/<date>/evidence/game-coverage-inventory.json`, schema `game_coverage_inventory_v1`: one record per game with per-category field statuses; count-only summary matrices (season by week by category, model version by category, storage source by category); conflict and vulnerability lists; source digests.
- **Human-readable:** `docs/plans/<date>/game-coverage-report.md`: coverage matrices, gaps, ranked vulnerabilities and the minimum Step 1.5 requirements derived from the findings.
- **Narrative:** a session log.

Example record (illustrative values only; no outcomes):

```json
{
  "schema": "game_coverage_inventory_v1",
  "season": 2026,
  "week": 9,
  "game_id": 0,
  "universe_source": "schedule@85c47f75",
  "identity": {
    "status": "ORIGINAL_PUBLISHED",
    "home_team_id": "<stable id>",
    "away_team_id": "<stable id>",
    "neutral_site": false,
    "kickoff": "<ISO timestamp>",
    "schedule_revisions": [{"version": "<dataset version>", "week": 9, "orientation": "as_published"}]
  },
  "forecast": {
    "status": "VERIFIED_EQUIVALENT_COPY",
    "model_id": "<model>",
    "release_id": "<release>",
    "locator": "<source locator>",
    "sha256": "<digest>",
    "created_at": "<ISO timestamp>",
    "cutoff_at": "<ISO timestamp>"
  },
  "market": {
    "status": "RAW_INPUTS_ONLY",
    "provider": "<provider>",
    "captured_at": "<ISO timestamp>",
    "line_tag": "cfbd_retrospective"
  },
  "result_and_grading": {
    "status": "ORIGINAL_PUBLISHED",
    "result_present": true,
    "grade_present": true,
    "sha256": "<digest over canonical bytes>"
  },
  "reproducibility": {"status": "RECONSTRUCTED"},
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
                        "MISSING": 0, "NOT_APPLICABLE": 0},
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

Offline tests use a fake R2, a disposable PostgreSQL, and synthetic outcome columns that prove the guards refuse.

## 10. Access requirements

Read access (Phase 2):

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
| CSV export preservation | `CFB_R2_ARCHIVE_WRITE_*` plus the new prefix lock rule | Conditional `PutObject` under `archives/serving-row-exports/v1/` only |

## 11. Phases and gates

Each gate is separately authorized.

1. **Phase 0:** design the CSV backup. The owner adds the lock rule and authorizes the write.
2. **Phase 1:** offline module, CLI and tests (no access).
3. **Phase 2:** read-only live inventory, after owner authorization of the read access in section 10.
4. **Phase 3:** the report and the Step 1.5 minimum requirements.

## 12. Acceptance criteria and validation

- Every universe game has exactly one record.
- Every field has exactly one status.
- The matrices reconcile to the universe totals.
- Every digest traces to a source.
- The outcome-blind scanner passes.
- No writes: Neon size and history are unchanged, and archive orphan audits are unchanged.
- Gates: `make check`, `mkdocs build --strict`, and a secret and path scan.

## 13. Questions the inventory must answer for Step 1.5

The contract lists questions, not answers:

- Which games have an immutable original?
- Which have only equivalent copies?
- Which need append-only results and corrections?
- Which lines are retained pre-kickoff versus CFBD retrospective?
- Which records exist in only one place (Neon, local disk, or an expiring Actions artifact)?
- Which universe games have no forecast in any source?
