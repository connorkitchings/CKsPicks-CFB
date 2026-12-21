# Session: N1b Task 5 Live Synthetic Cloudflare R2 Rehearsal

## TL;DR

- **Worked On:** Owner-authorized execution of `N1b` Task 5 (standard unlocked live synthetic Cloudflare R2 rehearsal) against the dedicated `cks-picks-cfb-archive` bucket from `infra/n1b-r2-release-archive` (`475e8848`).
- **Outcome:** **13 of 13 mandatory checks passed on the first run (`109.8s`, exit code `0`, `overall_passed=true`, zero retries, zero unresolved aborts, zero deletions).** Verified live Cloudflare R2 `403 AccessDenied` read-only enforcement, `412 PreconditionFailed` on both `PutObject(IfNoneMatch="*")` and `> 5 MiB` `CompleteMultipartUpload(IfNoneMatch="*")`, confirmed `AbortMultipartUpload` cleanup on an interrupted multipart upload, `botocore 1.42.48` checksum/path-style compatibility, immediate `ListObjectsV2` strong consistency, concurrent write convergence, and independent anchored byte-exact recovery.
- **Plan Contract:** [`docs/plans/2026-12-20/n1b-r2-release-archive-transport.md`](../../docs/plans/2026-12-20/n1b-r2-release-archive-transport.md)
- **Receipt:** [`session_logs/2026-12-20/n1b-03-live-rehearsal-receipt.json`](n1b-03-live-rehearsal-receipt.json) (secret-scanned clean)
- **Approval / Status:** `Implemented` (standard live rehearsal complete; optional Bucket Lock `409` experiment deferred to a separate follow-up).
- **Blockers:** `None`
- **Next:** Plan and implement `N1c` (isolated disposable PostgreSQL restoration and `season/release.py` readback equivalence from R2 archives).

**tags:** ["rehearsal", "infrastructure", "archive", "r2", "n1b", "live-verification"]

## Context and Decisions

- Verified worktree `.worktrees/n1a-local-release-archive` clean on `infra/n1b-r2-release-archive` at exact commit `475e8848` (preserving `infra/n1a-local-release-archive` at `9acaa719` and leaving `dev` / Claude's V6 research untouched).
- Loaded strictly the 8 `CFB_R2_ARCHIVE_{READ,WRITE}_*` variables (plus lake bucket names for denylist verification) from repository root `.env` without modifying `.env` or printing secrets; verified matching account IDs, distinct reader/writer credentials, and target bucket `cks-picks-cfb-archive`.
- Executed under fresh auto-generated prefix `rehearsal/n1b/20261220173425z-9e08cc5d` (no `--locked-rehearsal-id`, no canonical prefix access, no existing data buckets, no Neon, no real 2026 datasets).

## Live Rehearsal Results (13/13 Mandatory Checks Passed)

| Check | Result | Live Evidence Observed |
|---|---|---|
| `cold_start_prefix_empty` | Passed | Prefix `rehearsal/n1b/20261220173425z-9e08cc5d` verified empty via `ListObjectsV2(MaxKeys=1)` |
| `readonly_positive_read_list` | Passed | `ckspicks-archive-reader` succeeded on `ListObjectsV2` |
| `readonly_negative_write_probe` | Passed | `ckspicks-archive-reader` rejected on `PutObject(IfNoneMatch="*")` with exact HTTP `403` + `AccessDenied` |
| `conditional_put_412_probe` | Passed | `PutObject(IfNoneMatch="*")` returned exact HTTP `412` + `PreconditionFailed`; `conflicts_412_count` incremented; original bytes preserved (`sha256=141f6230...`) |
| `conditional_multipart_412_probe` | Passed | `CompleteMultipartUpload(IfNoneMatch="*")` on `5,505,024`-byte 2-part upload returned exact HTTP `412` + `PreconditionFailed`; original bytes preserved (`sha256=4ab57c8c...`) |
| `interrupted_multipart_abort_probe` | Passed | `Part 1` (`5 MiB`) uploaded, interrupted at `Part 2`, primary error preserved, `AbortMultipartUpload` confirmed (`cleanup_status="confirmed"`, `abort_unresolved=0`), `HeadObject -> 404` |
| `primary_resume_v2_19file` | Passed | Published `bundle-2026-586eb51deb5f4553d05d3d0a5d072d95` + `preview-season-2026-c73df9e8e639e8c7c63ebcd0` binding; 19 files extracted byte-identically |
| `independent_reader_strong_consistency` | Passed | Fresh `R2ArchiveStoreReader` immediately resolved via `ListObjectsV2`, authenticated (`AUTHENTICATED`) against local-derived `TrustedArchiveAnchor`, verified binding |
| `historical_core_v1_18file` | Passed | Published `bundle-2026-fddc78ee90349032e0c908eee811c332`; 18 files extracted byte-identically |
| `idempotent_and_cross_encoder_reuse` | Passed | Identical re-publish and `compresslevel=1` cross-encoder re-publish reused exact `archive_manifest_sha256=70e0a96f...` |
| `three_way_conflict_classification` | Passed | Class A default refused, Class B refused, Class C refused, Class A allowed (`bundle-2026-97174aab59b5443090c25f510393c3ba`) & anchor-disambiguated |
| `concurrent_publish_race` | Passed | Two concurrent writer threads converged on `bundle-2026-4a1b9fc28a5d4f13d8e2cf09911ec2c9` |
| `multipart_over_5mib_roundtrip` | Passed | `5,505,024` raw bytes $\rightarrow$ `5,506,722` gzip stored bytes uploaded via multipart (`IfNoneMatch="*"`) and verified via independent reader SHA-256 readback |

## Measured Storage, Transfer, and Operation Metrics

- **Elapsed durations:** Total `109.77s` (`publish_ms=27,703.46`, `independent_verify_ms=17,423.37`, `extract_ms=14,286.71`).
- **Writer volume & deduplication:** `11,686,577` raw bytes processed (`11,156,239` compressed bytes), `30` new blobs + `13` new metadata objects uploaded, `64` blob reuses + `9` metadata reuses.
- **API request counts:**
  - *Writer:* `PutObject=52`, `HeadObject=138`, `GetObject=339`, `CreateMultipartUpload=3`, `UploadPart=6`, `CompleteMultipartUpload=3`, `AbortMultipartUpload=1` (`conflicts_412_count=10`, `retries={}`, `ambiguous_writes=0`, `multipart_aborts_unresolved=0`).
  - *Independent Reader:* `GetObject=296`, `HeadObject=26`, `ListObjectsV2=9` (`retries={}`).
  - *Probe-isolated interrupted multipart:* 1 `CreateMultipartUpload` + 1 `UploadPart` (Part 1) + 1 `AbortMultipartUpload` (confirmed) + 1 `HeadObject` (`404`).
- **Peak local temp staging:** Writer `5,506,722` bytes (`~5.25 MiB`); Reader `77,027` bytes (`~75 KiB`).
- **Orphan accounting (`audit_archive_orphans`):** `4` committed bundles referencing `29` blobs (`54,114` bytes); `1` unreferenced blob (`5,506,722` bytes, `blobs/sha256/e6/e60ce74e...`) corresponding exactly to the standalone `multipart_over_5mib_roundtrip` synthetic test blob uploaded outside any bundle manifest; `0` uncommitted manifests; `0` uncommitted run claims; `0` unparseable manifests. Including `_probes/` (`5,505,074` bytes), total synthetic storage written under `rehearsal/n1b/20261220173425z-9e08cc5d/` is `~11.07 MB` (zero deletions performed).

## Files Modified

- `session_logs/2026-12-20/n1b-03-live-rehearsal-receipt.json` — Sanitized, secret-scanned Task 5 live rehearsal receipt.
- `session_logs/2026-12-20/n1b-03-live-r2-rehearsal.md` — This live rehearsal session log.
- `docs/plans/2026-12-20/n1b-r2-release-archive-transport.md` — Updated contract status to `Implemented` (standard rehearsal complete) and recorded Task 5 live evidence.

## Validation

- [x] Pre-flight credential & worktree validation (`475e8848`, `cks-picks-cfb-archive`, matching account IDs, distinct credentials, zero secrets printed)
- [x] Live synthetic rehearsal (`13/13` mandatory checks passed, `overall_passed=true`, exit code `0`)
- [x] Automated secret scan on `session_logs/2026-12-20/n1b-03-live-rehearsal-receipt.json` (zero `.env` secrets/keys/passwords/URLs/account IDs present)
- [x] `git diff --check` and `mkdocs build --strict`

## Amendments and Blockers

- `None` (optional Bucket Lock `409` experiment deferred to a separate follow-up per owner direction).

## Handoff Notes

- **Resume at:** Plan `N1c` (isolated disposable PostgreSQL restoration and `season/release.py` readback equivalence from archived R2 bundles).
- **Watch out for:** `N1b` proves R2 immutable preservation and byte-exact recovery only; do not authorize Neon production pruning (`N2`) until `N1c` proves PostgreSQL restoration equivalence and `N1d` backfills historical 2026 releases (with indefinite Bucket Lock enabled on `archives/season-releases/v1/`).
