# Session: N1d Phase 3 Single-Bundle Canonical R2 Backfill Pilot

## TL;DR

- **Worked On:** Wrote the first canonical release archive to R2 (`cks-picks-cfb-archive`, `archives/season-releases/v1`) for the pilot run `season-2026-85c47f754f2351405181a679` (bundle `bundle-2026-e0333469ec316215afa9f3d1791fc9ef`), verified it with an independent read-only readback, restored both environments into a disposable PostgreSQL, and reran the identical command once to prove idempotence.
- **Outcome:** **Passed.** Write run and rerun both `exit code 0`, `overall_passed=true`, `cluster_cleaned_up=true`. Both Preview and Production restored readback `256538df673c42e9f6d5b7103cd8abc4dc87a7e8f835c9a1fff5cfed79fb5d14`, equal to the pinned inventory digest and the pinned live Neon digest. Canonical R2 holds exactly `24` objects (`19` blobs plus `5` metadata) with `0` multipart uploads.
- **Scope:** Only the pilot bundle and its single verification rerun. The other nine eligible bundles, retention rules, live Neon, pruning, V6, deploys and pushes were not touched.
- **Contract:** [`docs/plans/2026-12-20/n1d-historical-backfill.md`](../../docs/plans/2026-12-20/n1d-historical-backfill.md)
- **Blockers:** None. Next: owner authorization for the remaining nine bundles.

## Pre-flight evidence (all passed before the first write)

| Check | Result |
|---|---|
| Archive suites (`test_season_archive_local`, `_r2`, `_inventory`, `_restore_pg`, `_backfill`) with `-W error`, database variables absent | `89 passed, 0 failed, 0 skipped` |
| Inventory `n1d-02-inventory-report.json` SHA-256 | `d5ff01cb…` as pinned |
| Dry-run receipt `n1d-04a-…-receipt.json` SHA-256 | `7246ff8a…` as pinned |
| Reader and writer bucket, prefix | `cks-picks-cfb-archive`, `archives/season-releases/v1` |
| Reader and writer credentials | Access keys and secrets differ, `validate_reader_writer_pair()` passed, neither bucket is a lake bucket |
| Writer multipart policy | `allow_multipart_uploads=False`, single-part cap `67,108,864 B` (64 MiB) |
| Retention record `n1d-03-retention-configuration.md` | Rule `canonical-season-releases-v1-indefinite`, Enabled, prefix-scoped (re-read, unchanged). The S3 tokens cannot read Cloudflare lock rules, so lock behavior is evidenced at runtime (see below) |
| Snapshot S0 (reader listing of canonical prefix, writer bucket-wide multipart listing) | `0` objects, `0` multipart uploads |
| Pilot dry run, reader only | `exit 0`, `processed_runs_count=1`, `already_archived=false`, both bindings `false`, `writer_metrics=null`, reads `HeadObject` only (`3`) |
| `select_eligible_backfill_entries(inventory, run_ids=[pilot])` | Exactly one entry |

### Safeguard 1: identity confirmation before the first write

Evidence: [`n1d-04b-canonical-backfill-pilot-identity-table.json`](n1d-04b-canonical-backfill-pilot-identity-table.json).

- `inspect_local_prepared_candidate` with the pinned exceptions root (source `working_tree`) matched the pinned inventory on `run_id`, `bundle_id`, `run_manifest_sha256`, `verification_sha256`, `projection_payload_sha256` and `projection_checks_sha256`.
- Both release IDs equal `compute_release_id(environment, run_id)`: `preview-season-2026-85c47f754f2351405181a679` and `production-season-2026-85c47f754f2351405181a679`.
- The dry-run receipt agrees on run ID, bundle ID and the unarchived state.
- `19` artifact descriptors (blobs) plus `5` metadata objects (archive manifest, scientific identity, bundle registration, `2` release bindings) is `24` objects. Every descriptor's raw SHA-256 equals the SHA-256 of the file on disk.
- Compressed (gzip, level 6) blob sizes sum to `11,886,158 B` and raw sizes to `99,793,343 B`, both equal to the inventory values. The largest compressed blob is `7,326,405 B`, well inside the 64 MiB cap. The cap applies to the compressed blob. The largest raw file (`serving-projections.json`, `94,217,176 B`) is not compared against it.
- The 2026-12-21 dry-run receipt does not list per-bundle object counts, so the `19 + 5` footprint comes from the local descriptors, not from that receipt.

## Pilot write (B)

Receipt: [`n1d-04b-canonical-backfill-pilot-receipt.json`](n1d-04b-canonical-backfill-pilot-receipt.json). Command: `backfill_r2_archive.py --confirm-canonical-backfill --run-id season-2026-85c47f754f2351405181a679` with the pinned inventory, `--pg-bin-dir /opt/homebrew/bin`.

| Criterion | Result |
|---|---|
| Exit, `overall_passed`, `cluster_cleaned_up` | `0`, true, true |
| `trust_status`, `manifest_representation_authenticated` | `AUTHENTICATED`, true |
| Preview and Production: `binding_verified`, `disposable_pg_verified`, `neon_live_readback_matched` | all true; readback `256538df…` for both |
| Production `preview_proof_verified` | true |
| Orphan audit | `0` orphaned blobs, `0` uncommitted manifests, `0` uncommitted runs, `0` unparseable keys; `19` referenced blobs, `11,886,158 B` |
| Writer operations | `PutObject 24`, `HeadObject 27`, `GetObject 68`. No `CreateMultipartUpload`, no `UploadPart` |
| New uploads | `19` blobs, `5` metadata. Reused `0`. Conflicts: `412` = `0`, lock `409` = `0` |
| Duration | `210.1 s` total. Peak temp staging: reader `94,217,176 B`, writer `7,326,405 B` |

### Snapshot S1 and independent readback

Evidence: [`…-canonical-snapshots.json`](n1d-04b-canonical-backfill-pilot-canonical-snapshots.json), [`…-readback-rehash.json`](n1d-04b-canonical-backfill-pilot-readback-rehash.json).

- Reader listing: exactly `24` objects (`19` under `blobs/sha256/`, the archive manifest, scientific identity, bundle registration, `2` bindings). Every non-blob key contains this run ID or bundle ID, and every blob key is one of the `19` stored digests from the manifest. Blob bytes total `11,886,158`.
- Writer `ListMultipartUploads`, bucket-wide: `0`.
- A reader-only pass downloaded all `19` blobs: stored SHA-256 and size match the manifest, and after gunzip the raw SHA-256 matches both the manifest and the local file. `verify_archive_bundle(require_registered=True)` passed. That check passed no trust anchor, so it reports `SELF_CONSISTENT_UNANCHORED`. The anchored `AUTHENTICATED` result comes from the CLI runs above.

## Idempotence rerun (C)

Receipt: [`n1d-04b-canonical-backfill-pilot-rerun-receipt.json`](n1d-04b-canonical-backfill-pilot-rerun-receipt.json). Identical command, run once.

| Criterion | Result |
|---|---|
| Exit, `overall_passed`, `cluster_cleaned_up` | `0`, true, true |
| `reused_existing_manifest` | true |
| `objects_uploaded_new` | blobs `0`, metadata `0` |
| Multipart operations | none |
| Verification, restore, equivalence | passed again for both environments, readback `256538df…`, `AUTHENTICATED`, orphan counts all `0` |
| Duration | `201.2 s` |
| Snapshot S2 vs S1 | Identical in keys, sizes, ETags and LastModified. Multipart uploads `0` |

### Safeguard 2: idempotency reported separately from Bucket Lock

- **Idempotency.** No object was rewritten: `0` new uploads, and S2 equals S1 byte for byte in keys, sizes, ETags and LastModified. The existing manifest was found, so no blobs were uploaded or re-checked for upload (blob reuse counter `0`; the blob HEAD-before-PUT path was not exercised because the manifest short-circuited it). `conflicts_412_count` was `0`.
- **Observed Bucket Lock behavior.** The `4` conditional metadata `PutObject` calls (scientific identity, bundle registration, `2` bindings) were answered with `409 ObjectLockedByBucketPolicy`. The tooling counted each as reuse (`conflicts_409_lock_count=4`, metadata reused `4`). This is runtime evidence that the lock is active on the canonical prefix. It is recorded separately from idempotency and is not a destructive probe: every request was the normal conditional write.
- The retention evidence `n1d-03-*` is referenced unchanged. No unconditional overwrite and no destructive probe was attempted.

### Cleanup

No `postgres`, `initdb` or `pg_ctl` process remained after either run, and no temporary data or staging directory from these runs was left in the temporary directory.

## Scan (D)

All emitted JSON files were scanned for the `.env` secret values (secret and access keys), account IDs, endpoint values, the lake bucket names, `/Users/`, `/Volumes/` and `http(s)://`. No hits. The CLI's own `assert_sanitized_inventory_json` ran on both receipts before they were written. Commands ran with a minimal environment: read steps got only `CFB_R2_ARCHIVE_READ_*`, the write steps added `CFB_R2_ARCHIVE_WRITE_*`, plus the lake bucket names for the denylist check. No database variable, `CFBD_API_KEY` or `PG*` was present.

## Evidence SHA-256

| File | SHA-256 |
|---|---|
| `n1d-04b-canonical-backfill-pilot-receipt.json` | `63d8ba9b71e654566c869c8028856f91cfa501badc0ac001a6ff4d99b327978e` |
| `n1d-04b-canonical-backfill-pilot-rerun-receipt.json` | `21ff01df2799373ec616ffd930f0ee9ed2d476c0661a6baa53ce88ff3f13f832` |
| `n1d-04b-canonical-backfill-pilot-canonical-snapshots.json` | `1f50bca66230189fd1575f023da87a020f0c4bfbe75a9e980a438fef44b456d5` |
| `n1d-04b-canonical-backfill-pilot-identity-table.json` | `229271981ce72a8977b0381826aee0c3a8fd3aecf8a1e552489b7dc03f3453a6` |
| `n1d-04b-canonical-backfill-pilot-readback-rehash.json` | `5b2456163bfdc0b51d399ae1b89b954f4f4bcabe46b0af07b713a30d0cbebec9` |

## Readiness for the remaining nine bundles

- The 2026-12-21 dry run validated all `10` eligible bundles with `187/187` artifact slots inside the 64 MiB cap (max `7,328,782 B`). The pilot behaved as that dry run projected: `24` objects, no multipart, `0` orphans.
- Measured pilot cost: about `210 s` per bundle for write plus verification plus two disposable restores. Peak writer staging is one blob. All ten bundles together project to `162` objects (`118` unique blobs) and `44.39 MiB`.
- No dry run or write touched the other nine bundles in this session. A write for them needs separate owner authorization.


## Partial-success status (Safeguard 3)

Not triggered. No criterion failed, so there are no outstanding operations and no recovery pending.
