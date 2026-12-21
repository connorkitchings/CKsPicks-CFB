# Session: N1d Phase 1 (Offline Inventory/Backfill Tooling + Read-Only Live 2026 Historical Inventory)

## TL;DR

- **Worked On:** Phase 1 (Tasks 1–3 ONLY) of the approved `N1d` contract inside `.worktrees/n1a-local-release-archive` on `infra/n1d-historical-backfill` (off `5fe56ad8`): implemented and offline-tested the read-only 2026 inventory engine + git-pinned exception resolver (`inventory.py`, `scripts/ops/inventory_2026_releases.py`) and inventory-pinned canonical backfill engine (`backfill.py`, `scripts/ops/backfill_r2_archive.py`), then executed the strictly read-only live 2026 inventory across Preview/Production Neon, local prepared directories, prior prune exports, and read-only R2 archive inspection.
- **Outcome:** All Phase 1A offline gates passed (`136 passed` in pure unit suites, `26 passed, 0 skipped` in disposable-PostgreSQL suites, plus Ruff, contracts, quality registry, strict MkDocs, CLI help, and `git diff --check`). Task 3 live read-only inventory succeeded on the first run (`exit code 0`, `2m37s`, zero writes to Neon/R2/local disk, `100%` live Neon readback verified across all `4` Preview and `4` Production retained releases), classifying all **`27` unique 2026 runs**: **`10` eligible complete prepared bundles** (`2` Neon-retained + `8` previously pruned, `542.84 MB` raw $\rightarrow$ `53.00 MB` gzip / `51.96 MB` est. deduped R2 stored), `1` unreleased local prepare, `3` Neon-only runs (`5` live Neon release rows flagged `NEON_PRUNE_BLOCKED`), `2` CSV-exported pruned runs, `11` metadata-only pruned runs, and **`0` partial/invalid local bundles**.
- **Plan Contract:** [`docs/plans/2026-12-20/n1d-historical-backfill.md`](../../docs/plans/2026-12-20/n1d-historical-backfill.md)
- **Pinned Inventory Report:** [`session_logs/2026-12-20/n1d-02-inventory-report.json`](n1d-02-inventory-report.json) (`sha256=d5ff01cbb983a397d12d41b015cd65d2ba36b8893e2aed5135d2fb40507aa00c`, secret-scanned & path-scanned clean)
- **Approval / Status:** `In Progress` — Phase 1 (Tasks 1–3) complete and validated; Phase 2 (lifecycle check + deferred 1-day Bucket Lock `409` rehearsal + permanent Indefinite Bucket Lock on `archives/season-releases/v1/`) and Phase 3 (canonical backfill writes) remain separately gated.
- **Blockers:** `None` (stopped after Phase 1 per contract gate).
- **Next:** Owner reviews this Phase 1 inventory report (including the `3` `NEON_ONLY_MISSING_PREPARED` runs and `CFB_MODEL_DATA_ROOT` mount note) and authorizes Phase 2 (Bucket Lock `409` rehearsal & permanent retention configuration).

**tags:** ["implementation", "inventory", "infrastructure", "archive", "r2", "postgres", "n1d"]

## Context and Decisions

- Worked exclusively inside `/Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.worktrees/n1a-local-release-archive` on `infra/n1d-historical-backfill` (off `5fe56ad8`), preserving `infra/n1a-local-release-archive` (`9acaa719`), `infra/n1b-r2-release-archive` (`e8766b88`), `infra/n1c-disposable-pg-restore` (`1187ee68`), root `dev`, and Claude's V6 research untouched.
- Enforced server-side read-only Neon sessions (`default_transaction_read_only=on`, `season_release._server_read_only(cur)`) via the existing restricted Keychain pipeline wrappers (`with_preview_env.sh` `PREVIEW_DATABASE_URL` as `cks_preview_pipeline` and `with_production_pipeline_env.sh` `DATABASE_URL` as `cks_prod_pipeline` — zero Production owner login used).
- Enforced strict read-only R2 archive inspection via `CFB_R2_ARCHIVE_READ_*` only (`1` `ListObjectsV2` confirming `archives/season-releases/v1` is empty and `bucket_top_prefixes=["rehearsal/"]`, zero writes).
- **External drive note:** `CFB_MODEL_DATA_ROOT` is configured in `.env` but was not mounted during this scan (`DATA_ROOT_MOUNTED=False`). All local prepared directories under repository root `artifacts/season/2026/` (`epa-candidate/`, `preview/`) and `artifacts/season/2026/prune-2026-12-13/` were scanned. If older local prepared runs were previously moved to the external drive, re-running `inventory_2026_releases.py` with `--prepared-root external_data_root=<mount>` when mounted will include them cleanly.

## Live 2026 Inventory Findings

### Summary by Classification (`27` Unique 2026 Runs)

| Classification | Count | Canonical Backfill Eligible | Notes |
|---|---:|:---:|---|
| `COMPLETE_PREPARED_NEON_RETAINED` | **2** | **Yes (Tier 1)** | Week 15 `resume_v2` (`85c47f75` active Preview+Prod; `0b05a41b` Preview) |
| `COMPLETE_PREPARED_PREVIOUSLY_PRUNED` | **8** | **Yes (Tier 2)** | Weeks 7–9 across `core_v1` (`3`), `charts_v1` (`1`), pre-`0029` `resume_v1` (`4`); all `5` Week 8–9 runs resolved exact historical `score_reconciliation_exceptions.json` via git at `code_sha` |
| `COMPLETE_PREPARED_UNRELEASED_LOCAL` | **1** | No (D3 default) | Week 15 `resume_v2` (`86927208`) in `epa-candidate/` — valid 19-file bundle, never released |
| `NEON_ONLY_MISSING_PREPARED` | **3** | No (`NEON_PRUNE_BLOCKED`) | GitHub Actions runs retained in Neon (`98cfabfd` W14 Prod; `49d16064` W15 Prev+Prod; `82cd9df4` W15 Prev+Prod — `5` live release rows total) |
| `PRUNED_WITH_CSV_ROW_EXPORT` | **2** | No (non-`N1a` CSV only) | Week 13 (`8b2ab3d1`, `c660d8c8`) in `artifacts/season/2026/prune-2026-12-13/` (`52` CSV files, `278.4 MB` / `265.5 MiB`) |
| `PRUNED_METADATA_ONLY_IRRECOVERABLE` | **11** | No (metadata only) | Pruned `2026-11-15` / `2026-12-07` (`99c518e3`, `b7bc98eb`, `923f3c7b`, `ba909ab9`, `dfa7cc99`, `3921681d`, `5d50a63e`, `aca7b33d`, `d842113f`, `06917363`, `0a435fd6`) |
| `PARTIAL_OR_INVALID_LOCAL_PREPARED` | **0** | No | Zero corrupted or mismatched local prepared directories |

### Live Neon Branch State (Server-Enforced Read-Only + Full Readback Verified)

| Branch | Live `pg_database_size` | Releases | History Rows | Live Readback | Retained Releases |
|---|---:|---:|---:|:---:|---|
| **Preview** | `433.64 MB` | 4 | 3 | **4/4 passed** | `85c47f75` (active, `resume_v2`), `0b05a41b` (`resume_v2`), `82cd9df4` (`resume_v1`, prune-blocked), `49d16064` (`resume_v1`, prune-blocked) |
| **Production** | `424.80 MB` | 4 | 3 | **4/4 passed** | `85c47f75` (active, `resume_v2`), `82cd9df4` (`resume_v1`, prune-blocked), `49d16064` (`resume_v1`, prune-blocked), `98cfabfd` (`resume_v1`, prune-blocked) |

### All 10 Eligible Canonical Backfill Candidates (Measured Sizes)

| Week | Run ID | Projection Set | Class | Verified Envs | Pinned Exceptions | Raw Size | Gzip Size |
|---:|---|---|---|---|---|---:|---:|
| 7 | `season-2026-a45c8f0d77eb46e0b5a7604c` | `core_v1` | Tier 2 (Pruned) | Preview | none | 36.7 MB | 2.81 MB |
| 7 | `season-2026-58b22e1d6b2ffc4d752b105f` | `core_v1` | Tier 2 (Pruned) | Preview | none | 37.9 MB | 3.12 MB |
| 7 | `season-2026-d0272a48d3a0252fd4196db3` | `core_v1` | Tier 2 (Pruned) | Preview, Prod | none | 37.9 MB | 3.12 MB |
| 8 | `season-2026-b1e0ac13c88baf86b97ab213` | `charts_v1` | Tier 2 (Pruned) | Preview | `git:26d27a053b97` | 45.6 MB | 3.94 MB |
| 8 | `season-2026-ac3d6668440e1f3494ba92da` | `resume_v1` | Tier 2 (Pruned) | Preview | `git:7f49dfd353aa` | 46.9 MB | 4.15 MB |
| 8 | `season-2026-2cdf8916d915e21b3f25fa71` | `resume_v1` | Tier 2 (Pruned) | Preview, Prod | `git:5060aa60aad7` | 46.9 MB | 4.15 MB |
| 8 | `season-2026-125158328e025fb89c96ce0d` | `resume_v1` | Tier 2 (Pruned) | Preview, Prod | `git:e94cf35aeace` | 46.9 MB | 4.15 MB |
| 9 | `season-2026-7a59b8a92d0f7a85ca0a377b` | `resume_v1` | Tier 2 (Pruned) | Preview | `git:8156533366cf` | 53.8 MB | 4.89 MB |
| 15 | `season-2026-0b05a41b44b750330074c196` | `resume_v2` | **Tier 1 (Live)** | Preview | `working_tree` | 95.2 MB | 11.34 MB |
| 15 | `season-2026-85c47f754f2351405181a679` | `resume_v2` | **Tier 1 (Live)** | Preview, Prod | `working_tree` | 95.2 MB | 11.34 MB |

### Measured Storage & Cost Update (Replacing Pre-Inventory Estimates)

- **10 eligible 2026 bundles combined:** `569,212,498` raw bytes (`542.84 MB`) across `187` artifact slots (`118` unique artifacts, `69` cross-bundle reuses) $\rightarrow$ **`55,573,967` measured gzip bytes (`53.00 MB`, 10.24x compression)** $\rightarrow$ **`54,479,160` estimated deduped R2 bytes (`51.96 MB`)**.
- **Full-season Week 15 `resume_v2` bundle (`85c47f75`):** `95.2 MB` raw $\rightarrow$ **`11.34 MB` gzipped (8.4x compression)** vs. ~`90 MB`/branch in Neon PostgreSQL (~8x smaller in durable R2 than a single Neon branch!).
- **Projected 2027 season (38 releases, ~11.3 MB peak gzip per late-season close, smaller early-season weeks + Monday refresh dedup):** **~`0.30–0.45 GB`/season** stored in `cks-picks-cfb-archive` (< `$0.01/month` marginal even outside the shared 10 GB R2 Free Tier).

## Files Modified

- `src/cks_picks_cfb/season/archive/inventory.py` — New read-only 2026 inventory collector, git-pinned historical exception resolver, 7-way deterministic classifier, storage/dedup model, and secret/path sanitizer.
- `src/cks_picks_cfb/season/archive/backfill.py` — New inventory-pinned idempotent canonical backfill engine with dry-run, independent R2 verification, disposable PG equivalence, and orphan gating.
- `src/cks_picks_cfb/season/archive/__init__.py` — Exported `N1d` inventory and backfill APIs.
- `scripts/ops/inventory_2026_releases.py` — New strictly read-only 2026 inventory CLI.
- `scripts/ops/backfill_r2_archive.py` — New strictly gated canonical backfill CLI (Phase 3 — not executed in Phase 1).
- `tests/test_season_archive_inventory.py` — Offline unit & `FakeR2Client` tests for all 7 classes, git-pinned exceptions, prune exports, R2 audit, sanitization, and CLI.
- `tests/test_season_archive_backfill.py` — Offline `DisposablePgCluster` + `FakeR2Client` tests for read-only Neon collection, dry-run, Tier 1/2 backfill, idempotent rerun, crash resume, live readback mismatch, and non-eligible refusal.
- `session_logs/2026-12-20/n1d-02-inventory-report.json` — Secret-scanned, path-scanned Phase 1 live read-only 2026 inventory report (`sha256=d5ff01cbb983a397d12d41b015cd65d2ba36b8893e2aed5135d2fb40507aa00c`).
- `session_logs/2026-12-20/n1d-02-historical-2026-inventory.md` — This Phase 1 session log.
- `docs/plans/2026-12-20/n1d-historical-backfill.md` — Recorded Phase 1 completion status, pinned inventory SHA-256, and remaining Phase 2/3 gates.

## Validation

- [x] `PYTHONPATH=src:. ../../.venv/bin/pytest -q tests/test_season_archive_inventory.py tests/test_season_archive_local.py tests/test_season_archive_r2.py tests/test_season_release.py` (`136 passed in 33.80s`, sandboxed)
- [x] `DATABASE_URL="" PREVIEW_DATABASE_URL="" TEST_DATABASE_URL="" CFBD_API_KEY="" PYTHONPATH=src:. ../../.venv/bin/pytest -q tests/test_season_archive_restore_pg.py tests/test_season_archive_backfill.py` (`26 passed, 0 skipped in 47.65s`, offline local socket-only Postgres)
- [x] `../../.venv/bin/ruff check ...` and `../../.venv/bin/ruff format --check ...` (`All checks passed!`)
- [x] `PYTHONPATH=src:. ../../.venv/bin/python contracts/validation.py` (`Contracts validation passed.`)
- [x] `PYTHONPATH=src:. ../../.venv/bin/python -m cks_picks_cfb.quality --verify-registry` (`{"checks": 32, "problems": []}`)
- [x] `../../.venv/bin/mkdocs build --strict -d /tmp/n1d-mkdocs-check` (`Documentation built cleanly`)
- [x] `scripts/ops/inventory_2026_releases.py --help` and `scripts/ops/backfill_r2_archive.py --help` (clean exit `0`)
- [x] Task 3 live read-only inventory (`exit code 0`, `2m37s`, zero Neon/R2 writes, `4/4` Preview + `4/4` Production live readback verified, `archives/season-releases/v1` empty confirmed)
- [x] Automated secret/path scan on `session_logs/2026-12-20/n1d-02-inventory-report.json` (`SCAN_CLEAN: True`) and temp-dir hygiene (`LEFTOVER_DIRS: 0`)
- [x] `git diff --check`

## Handoff Notes

- **Resume at:** Owner reviews the `27`-run inventory and `10` eligible backfill candidates (`51.96 MB` est. stored in R2), confirms whether to check the external drive (`CFB_MODEL_DATA_ROOT`) when mounted, and authorizes **Phase 2** (R2 lifecycle verification + temporary 1-day Bucket Lock `409` rehearsal on `rehearsal-locked/n1b/` + permanent Indefinite Bucket Lock on `archives/season-releases/v1/`).
- **Watch out for:** Do NOT run `scripts/ops/backfill_r2_archive.py --confirm-canonical-backfill` (Phase 3) until Phase 2 Bucket Lock rehearsal passes and permanent Indefinite Bucket Lock is live on `archives/season-releases/v1/`; keep the `5` live `NEON_PRUNE_BLOCKED` release rows (`98cfabfd`, `49d16064`, `82cd9df4`) protected from pruning until a separate retention policy decision is made.
