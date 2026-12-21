# Session: N1c Task 5 Live Synthetic R2-to-Disposable-PostgreSQL Rehearsal

## TL;DR

- **Worked On:** Owner-authorized execution of `N1c` Task 5 (both D4 live synthetic Cloudflare R2-to-disposable-PostgreSQL rehearsal scenarios) against `cks-picks-cfb-archive` from `.worktrees/n1a-local-release-archive` on `infra/n1c-disposable-pg-restore` (`59a33e8d`).
- **Outcome:** **Both Scenario A (`3/3` mandatory checks, `19.05s`, read-only credentials only, zero R2 writes) and Scenario B (`14/14` mandatory checks, `184.56s`, fresh prefix `rehearsal/n1c/20261220230852z-2c79081c`) passed on the first run (`exit code 0`, `overall_passed=true`, `mandatory_checks_complete=true`, zero retries, zero orphaned blobs, zero leftover temp dirs).**
- **Plan Contract:** [`docs/plans/2026-12-20/n1c-disposable-pg-restore.md`](../../docs/plans/2026-12-20/n1c-disposable-pg-restore.md)
- **Receipts:**
  - Scenario A (read-only cross-session N1b restore): [`session_logs/2026-12-20/n1c-03-live-rehearsal-scenario-a-receipt.json`](n1c-03-live-rehearsal-scenario-a-receipt.json) (secret-scanned clean)
  - Scenario B (full 8-shape multi-era N1c matrix + rollback + orphans): [`session_logs/2026-12-20/n1c-03-live-rehearsal-scenario-b-receipt.json`](n1c-03-live-rehearsal-scenario-b-receipt.json) (secret-scanned clean)
- **Approval / Status:** `Implemented` — `N1c` complete (offline Phase 1 + final review hardening + Task 5 live synthetic Scenarios A & B).
- **Blockers:** `None`
- **Next:** Owner reviews `N1c` Task 5 results and authorizes the pre-`N1d` Bucket Lock `409` live follow-up (recommended) and/or `N1d` planning (historical 2026 release inventory and canonical R2 backfill).

**tags:** ["rehearsal", "infrastructure", "archive", "r2", "postgres", "n1c", "live-verification"]

## Context and Decisions

- Verified worktree `.worktrees/n1a-local-release-archive` clean on `infra/n1c-disposable-pg-restore` at exact commit `59a33e8d` (preserving `infra/n1a-local-release-archive` at `9acaa719`, `infra/n1b-r2-release-archive` at `e8766b88`, root `dev`, and Claude's V6 research untouched).
- Executed Scenario A first with strict read-only credential isolation: subprocess environment contained only the 4 `CFB_R2_ARCHIVE_READ_*` variables (plus lake bucket denylist names `CFB_R2_BUCKET` / `CFB_R2_PREVIEW_BUCKET`) and explicitly **zero** `CFB_R2_ARCHIVE_WRITE_*`, `DATABASE_URL`/`*DATABASE_URL*`, `PG*`, or `CFBD_API_KEY` variables.
- Proceeded to Scenario B only after Scenario A exited `0` with `overall_passed=true` and verified zero leftover temporary directories. Subprocess environment for Scenario B passed separate `CFB_R2_ARCHIVE_READ_*` and `CFB_R2_ARCHIVE_WRITE_*` credentials (validated via `validate_reader_writer_pair()`) with zero Neon/Postgres/CFBD variables.
- Both runs executed against air-gapped, socket-only `DisposablePgCluster` (`listen_addresses=''`, `unix_socket_permissions=0700`, private `0o700` dirs, live-equivalent non-superuser roles, canonical `contracts/migrations` `0000`–`0030`), targeting `cks-picks-cfb-archive` rehearsal prefixes exclusively (zero canonical `archives/season-releases/v1` access, zero live Neon access, zero Bucket Lock changes, zero deletions/pruning).

## Live Rehearsal Results

### Scenario A: Read-Only Cross-Session N1b Live Restore (`3/3` Mandatory Checks Passed)

- **Existing prefix:** `rehearsal/n1b/20261220173425z-9e08cc5d` (bucket `cks-picks-cfb-archive`, read-only credentials only)
- **Elapsed time:** `19,054.80 ms` (`19.05 s`)

| Check | Result | Live Evidence Observed |
|---|---|---|
| `n1b_resume_v2_19file_binding_restore` | Passed | Restored `bundle-2026-586eb51deb5f4553d05d3d0a5d072d95` via binding `preview-season-2026-c73df9e8e639e8c7c63ebcd0` (`projection_set=resume_v2`, `binding_verified=true`, `trust_status=AUTHENTICATED`, `manifest_representation_authenticated=true`, `readback_sha256=ad918968...`) |
| `n1b_core_v1_18file_restore` | Passed | Restored `bundle-2026-fddc78ee90349032e0c908eee811c332` via `(2026, season-2026-f6abd6e822966333f2374578)` (`projection_set=core_v1`, `resolved_chart_set=null`, `trust_status=AUTHENTICATED`, `readback_sha256=48b35cdc...`) |
| `cluster_teardown_verified` | Passed | Postmaster stopped cleanly and all disposable cluster/socket directories deleted (`cluster_cleaned_up=true`) |

### Scenario B: Fresh Multi-Era Synthetic N1c Matrix (`14/14` Mandatory Checks Passed)

- **Fresh prefix:** `rehearsal/n1c/20261220230852z-2c79081c` (bucket `cks-picks-cfb-archive`)
- **Elapsed time:** `184,561.79 ms` (`184.56 s`)

| Check | Result | Live Evidence Observed |
|---|---|---|
| `cold_start_prefix_empty` | Passed | Prefix verified empty via `ListObjectsV2(MaxKeys=1)` |
| `readonly_positive_read_list` | Passed | Read-only reader succeeded on `ListObjectsV2` |
| `era_core_v1_preview_restore` | Passed | `bundle-2026-b6fe865e...`, `resolved_chart_set=null`, `readback_sha256=db8e527e...` |
| `era_charts_v1_preview_restore` | Passed | `bundle-2026-ec98af9c...`, `resolved_chart_set=charts_v1`, `readback_sha256=46c7b94f...` |
| `era_charts_v2_pre_0029_preview_restore` | Passed | `bundle-2026-7cea1cfc...` (`pre_0029=true`), `resolved_chart_set=charts_v2`, `readback_sha256=68029ad6...` |
| `era_charts_v2_post_0029_preview_restore` | Passed | `bundle-2026-72fa8e19...` (`pre_0029=false`), `resolved_chart_set=charts_v2`, `readback_sha256=c6de8ba4...` |
| `era_charts_v3_preview_restore` | Passed | `bundle-2026-8fbbede4...`, `resolved_chart_set=charts_v3`, `readback_sha256=5ee69a71...` |
| `era_resume_v1_pre_0029_preview_restore` | Passed | `bundle-2026-16effbf9...` (`pre_0029=true`), `resolved_chart_set=charts_v2`, `readback_sha256=41c5c8f5...` |
| `era_resume_v1_post_0029_preview_restore` | Passed | `bundle-2026-50b8f7bd...` (`pre_0029=false`), `resolved_chart_set=charts_v2`, `readback_sha256=2134f7e1...` |
| `era_resume_v2_19file_preview_stage_only` | Passed | `bundle-2026-bb25d262...` staged cleanly (`status=staged`, `0` history/active rows, `readback_sha256=1c833539...`) |
| `era_resume_v2_19file_preview_activated_binding` | Passed | Preview binding activated and verified (`binding_verified=true`, `resolved_chart_set=charts_v3`, `readback_sha256=1c833539...`) |
| `era_resume_v2_19file_production_activated_with_preview_proof` | Passed | Production binding `production-season-2026-cb9c97f4afcec625a2db0cbd` activated with real disposable read-only Preview proof (`preview_proof_verified=true`, `binding_verified=true`, `readback_sha256=1c833539...`) |
| `multi_era_upgrade_and_owner_rollback_roundtrip` | Passed | `core_v1` $\rightarrow$ pre-`0029` `resume_v1` $\rightarrow$ `resume_v2` $\rightarrow$ rollback to `resume_v1` $\rightarrow$ rollback to `core_v1` $\rightarrow$ roll-forward to `resume_v2` (`6` transitions; `history_actions=["activate", "activate", "activate", "rollback", "rollback", "rollback"]`; final active `preview-season-2026-cb9c97f4afcec625a2db0cbd`) |
| `cluster_teardown_verified` | Passed | Postmaster stopped cleanly and all disposable cluster/socket directories deleted (`cluster_cleaned_up=true`) |

## Measured Storage, Transfer, and Timing Metrics

| Metric | Scenario A (Read-Only N1b) | Scenario B (Full 8-Shape N1c) |
|---|---|---|
| Total wall time | `19.05 s` (`19,054.80 ms`) | `184.56 s` (`184,561.79 ms`) |
| Writer raw / compressed volume | `0` / `0` (`writer_metrics=null`) | `920,046` raw B / `220,749` compressed B |
| Stored blobs in prefix (`audit_archive_orphans`) | Unchanged (`rehearsal/n1b/...` untouched) | `42` blobs (`94,263` bytes; `~92 KiB`), `8` committed bundles |
| Cross-bundle blob reuse | N/A | `103` blob reuses (`~89.8%` combined compression + dedup reduction vs raw bytes) |
| Metadata objects uploaded | `0` | `26` (`8` manifests, `8` scientific-identity claims, `8` bundle registrations, `2` release bindings) |
| Orphan / integrity audit | N/A | `0` orphaned blobs (`0` B), `0` uncommitted manifests, `0` uncommitted runs, `0` unparseable keys |
| Writer R2 API calls | `0` | `PutObject=68`, `HeadObject=181`, `GetObject=318` (`retries={}`, `412=0`, `409=0`) |
| Independent reader R2 API calls | `GetObject=110`, `HeadObject=9`, `ListObjectsV2=1` (`retries={}`) | `GetObject=550`, `HeadObject=30`, `ListObjectsV2=4` (`retries={}`) |
| Peak local temp staging | Reader `77,027` B (`~75 KiB`), Writer `0` B | Reader `77,027` B (`~75 KiB`), Writer `5,595` B |

## Remaining Limitations & N1d Readiness Assessment

- **What `N1c` now proves:** End-to-end live Cloudflare R2 $\rightarrow$ isolated disposable PostgreSQL restoration and `season/release.py` read-only serving-state equivalence (`DISPOSABLE_PG_RESTORATION_VERIFIED`, `SERVING_STATE_READBACK_EQUIVALENT`) across all 8 historical and current projection shapes (`core_v1`, `charts_v1`, pre/post-`0029` `charts_v2`, `charts_v3`, pre/post-`0029` `resume_v1`, 18-file and 19-file `resume_v2`), both Preview and Production (with real read-only Preview proof), multi-era upgrade/rollback round-trips, strict role/trigger/ACL enforcement, and cross-session read-only recovery of previously archived `N1b` bundles.
- **Remaining limitations (explicitly out of `N1c` scope):**
  1. **Synthetic bundles only:** Real 2026 Neon/local prepared runs (with real multi-MB `serving-projections.json` payloads, historical pre-`0025`/`0026`/`0027`/`0029`/`0030` nuances, and any real-world metadata edge cases) have not yet been inventoried or restored (`N1d`).
  2. **Bucket Lock `409` live proof still deferred:** Indefinite Object/Bucket Lock on `archives/season-releases/v1/` has not been enabled or live-verified (`409` probe). This remains a hard prerequisite before canonical `N1d` backfill or any `N2` pruning eligibility.
  3. **macOS sandbox `shmget`:** Running disposable PostgreSQL locally on macOS requires executing outside Seatbelt with empty DB/provider env vars.
  4. **Scenario A `core_v1` manifest pin:** The saved `N1b` receipt pinned `archive_manifest_sha256` for the primary `resume_v2` bundle only; `core_v1` was cross-session authenticated via deterministic content/invariant digests (`content_authenticated=true`, `manifest_representation_authenticated=false`).
  5. **No Neon pruning (`N2`) authorized:** `N1d` canonical historical backfill + readback certification and `N1e` weekly automation integration must complete before `N2` retention/pruning design and execution.
- **N1d Readiness Assessment: READY TO PLAN `N1d` (with one pre-backfill gate)**
  - **Code & transport readiness:** `N1a` (local archive contract), `N1b` (immutable R2 transport), and `N1c` (disposable PostgreSQL restoration & serving equivalence) are all implemented and live-rehearsed cleanly on synthetic data with zero defects.
  - **Pre-`N1d` canonical write gate:** Before executing canonical `N1d` writes into `archives/season-releases/v1/`, complete the deferred Bucket Lock `409` rehearsal on `rehearsal-locked/n1b/<slug>` and enable indefinite Bucket Lock on `archives/season-releases/v1/`, then inventory all existing 2026 Neon releases and local prepared artifacts to classify which historical releases have complete local prepared runs vs. require reconstruction or exception handling.

## Files Modified

- `session_logs/2026-12-20/n1c-03-live-rehearsal-scenario-a-receipt.json` — Sanitized, secret-scanned Scenario A live receipt.
- `session_logs/2026-12-20/n1c-03-live-rehearsal-scenario-b-receipt.json` — Sanitized, secret-scanned Scenario B live receipt.
- `session_logs/2026-12-20/n1c-03-live-restore-rehearsal.md` — This Task 5 live rehearsal session log.
- `docs/plans/2026-12-20/n1c-disposable-pg-restore.md` — Updated contract status to `Implemented` and recorded Task 5 live evidence.

## Validation

- [x] Pre-flight worktree (`59a33e8d`) & credential isolation check (distinct reader/writer keys, matching account ID, bucket `cks-picks-cfb-archive`, zero secrets printed)
- [x] Scenario A live read-only rehearsal (`3/3` checks passed, `overall_passed=true`, `19.05s`, `writer_metrics=null`, exit code `0`)
- [x] Scenario B live full 8-shape matrix rehearsal (`14/14` checks passed, `overall_passed=true`, `184.56s`, `0` orphaned blobs, exit code `0`)
- [x] Automated secret scan on both JSON receipts against `.env` secrets, local paths, DB URLs, and R2 endpoints (`SCAN_CLEAN`)
- [x] Temp directory hygiene check (`/tmp` and `tempfile.gettempdir()`: `0` leftover `cks-pg-*`, `cfb-disposable-pg-*`, or `cfb-archive-restore-*` directories)
- [x] `mkdocs build --strict` and `git diff --check`
