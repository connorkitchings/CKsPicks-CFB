# Session: N1d Phase 3 Canonical R2 Backfill of the Remaining Nine Bundles

## TL;DR

- **Worked On:** Wrote the remaining nine eligible 2026 release bundles to canonical R2 (`cks-picks-cfb-archive`, `archives/season-releases/v1`), one bundle per invocation, then verified, restored and re-ran them. With the pilot (`season-2026-85c47f75…`, [`n1d-04b`](n1d-04b-canonical-backfill-pilot.md)), all ten eligible bundles are archived.
- **Outcome:** **Passed. Step 1.2 is complete.** Every write receipt shows `exit 0`, `overall_passed=true`, `cluster_cleaned_up=true`, `AUTHENTICATED`. The bucket holds `162` objects (`118` blobs, `10` manifests, `10` scientific identities, `10` registrations, `14` bindings), `0` multipart uploads at every snapshot. All `14` bindings restored into a disposable PostgreSQL with readback equal to the inventory digest and to the live Neon digest (`2` Neon-retained bundles) or the committed prune export (`8` pruned bundles).
- **Scope:** Only the nine named bundles. The pilot's `24` objects are unchanged. Live Neon, retention rules, pruning, V6, deploys and pushes were not touched.
- **Blockers:** None. Next: Step 1.3 (classify every retained release); Neon pruning and N2 stay separately gated.

## Pre-flight evidence (all passed before the first write)

| Check | Result |
|---|---|
| Archive suites (`local`, `r2`, `inventory`, `restore_pg`, `backfill`) with `-W error`, no database variables | `89 passed, 0 failed, 0 skipped` |
| Pinned files re-hashed | Inventory `d5ff01cb…`, dry-run receipt `7246ff8a…`, pilot receipts `63d8ba9b…`, `21ff01df…`, `1f50bca6…`, prune exports `17813c16…` and `3d2fe325…` all as pinned |
| Bucket, prefix, credentials | Canonical bucket and prefix; reader and writer keys differ; `validate_reader_writer_pair()` passed; neither bucket is a lake bucket; writer multipart disabled, `67,108,864 B` cap |
| Retention record `n1d-03-*` | Unchanged |
| Snapshot T0 | Listing equals the committed pilot snapshot S2 exactly (`24` objects, same keys, sizes, ETags, LastModified); `0` multipart uploads |
| Reader-only dry run, nine runs | `exit 0`, `processed_runs_count=9`, every `already_archived=false` and every binding `false`, `writer_metrics=null`, `HeadObject` only (`21`). `select_eligible_backfill_entries` returns exactly the nine |
| Identity tables | Six identity digests match the inventory; release IDs equal `compute_release_id`; descriptor raw SHA-256 equals the file (or pinned exceptions bytes); every compressed blob within 64 MiB; gzip and raw totals equal `measured_gzip_bytes` and `raw_size_bytes` for all nine |
| Local rehearsal (offline) | Each bundle published to a local store and restored in one disposable PostgreSQL cluster; readback equals the inventory digest and the export (or live) digest for every binding. Union `118` unique blobs, `162` objects; expected new blobs `99`, new objects `138`; cluster stopped cleanly |

One tool note: my first identity run compressed the working-tree exceptions file instead of the pinned git bytes for five bundles, giving a gzip total about `395 B` off. That was a defect in the scratch helper (the pinned temp directory had already been cleaned up), not in the archive. Re-read inside the context, all totals match.

### Gap closed: independent check against the prune exports

`run_canonical_backfill` compares the restored readback only with the inventory digest and the live Neon digest, so for pruned bindings `neon_live_readback_matched` stays `null`. I compared each pruned binding's readback with the `readback_sha256` of its activation row in the committed prune exports ([`equivalence matrix`](n1d-04c-canonical-backfill-remaining-equivalence-matrix.json)). This only adds a check.

## Per-bundle writes (B)

Order: Neon-retained first, then the three pruned bundles with two environments, then the five Preview-only bundles. Each bundle used its own `backfill_r2_archive.py --confirm-canonical-backfill --run-id <run>` with the pinned inventory and its own receipt. After each bundle the receipt and a fresh listing were checked: every binding `binding_verified` and `disposable_pg_verified`, readback equal to expectation, `preview_proof_verified` for each Production binding, orphan counts `0`, no multipart operations, new uploads equal to the rehearsal prediction, blob reuse equal to the predicted shared blobs, no `409` and no `412`; the new listing contained every earlier key unchanged plus exactly the new keys.

| Run | Bundle | New blobs / metadata | Reused blobs | Bindings | Readback | Duration |
|---|---|---|---|---|---|---|
| `0b05a41b` | `bundle-2026-dc5af482d21b00c98b07c92c7cec5ee5` | 6 / 4 | 13 | 1 | `ce4ff5d2…` | 131 s |
| `12515832` | `bundle-2026-6ef2d263737035c91e80eb9f40c900e3` | 18 / 5 | 1 | 2 | `43349ac3…` | 109 s |
| `2cdf8916` | `bundle-2026-3eb5ba3cd1a4a6987ed08de745358880` | 10 / 5 | 9 | 2 | `6b52cdf0…` | 105 s |
| `d0272a48` | `bundle-2026-b90d191b8dfbcde394c4f617ec7ecced` | 17 / 5 | 1 | 2 | `e667c99c…` | 90 s |
| `58b22e1d` | `bundle-2026-a1e7ceddbea718565fb674183e0325bc` | 5 / 4 | 13 | 1 | `8a29de31…` | 52 s |
| `a45c8f0d` | `bundle-2026-851fdc60fa24a1ff2ac0ba543af2fdfb` | 10 / 4 | 8 | 1 | `58b86165…` | 54 s |
| `7a59b8a9` | `bundle-2026-c768a8208aa45ff7d38e257dd14055ec` | 18 / 4 | 1 | 1 | `de7659e0…` | 76 s |
| `ac3d6668` | `bundle-2026-1e66fdd1eab306824d786f66a3bdd7a4` | 5 / 4 | 14 | 1 | `f67efd9c…` | 65 s |
| `b1e0ac13` | `bundle-2026-1192a3ee0f6be2d2083bd08d711a8b48` | 10 / 4 | 9 | 1 | `2ea2b95b…` | 68 s |

Snapshots `T1` to `T9` grew the listing `24 → 34 → 57 → 72 → 94 → 103 → 117 → 139 → 148 → 162`, each with `0` multipart uploads.

## Independent readback (C)

Evidence: [`readback re-hash`](n1d-04c-canonical-backfill-remaining-readback-rehash.json).

- Reader only: all `118` unique blobs were downloaded; stored SHA-256 and size match the manifests, and after gunzip the raw SHA-256 matches the manifest and the local file. The union of manifest blob references is `118` blobs, equal to the blob set.
- `verify_archive_bundle(require_registered=True)` passed for all `10` bundles; `resolve_release_binding` resolved all `14` bindings to the right bundle.
- Pilot preservation: the pilot's `24` objects in the final listing are byte-identical (key, size, ETag, LastModified) to the committed S2. Blobs reused by later bundles keep their original ETag and LastModified (each snapshot compared against its predecessor).

## Idempotence rerun (D)

Receipt: [`rerun receipt`](n1d-04c-canonical-backfill-remaining-rerun-receipt.json). One invocation for the same nine runs: `exit 0`, `overall_passed=true`, `cluster_cleaned_up=true`, `reused_existing_manifest=true` for all nine, `0` new uploads, `0` multipart operations, verification, restore and equivalence passed again, orphan audit `0` (`118` referenced blobs, `46,551,161 B`). Snapshot `T_final` equals `T9` (`162` objects, `0` multipart uploads). No `postgres` process and no leftover temporary directory remained.

### Observed lock behavior (separate from idempotence)

The rerun made `30` conditional `PutObject` calls (`9` scientific identities, `9` registrations, `12` bindings; manifests and blobs are checked by read, not rewritten). All `30` were answered with `409 ObjectLockedByBucketPolicy` (`conflicts_409_lock_count=30`, `412` count `0`) and counted as reuse, as in the pilot rerun (`4` of `4`). The lock is active on the canonical prefix; this is not a destructive probe. The first-write runs had `0` such conflicts.

## Archive coverage matrix

| Class | Run | Bundle | Projection set | Objects (new blobs + reused blobs + metadata) | Bindings | Readback vs digest | Restore |
|---|---|---|---|---|---|---|---|
| Neon-retained (pilot) | `85c47f75` | `bundle-2026-e0333469ec316215afa9f3d1791fc9ef` | `resume_v2` | 19 + 0 + 5 = 24 | preview, production | `256538df…` = live Neon | restored, passed |
| Neon-retained | `0b05a41b` | `bundle-2026-dc5af482d21b00c98b07c92c7cec5ee5` | `resume_v2` | 6 + 13 + 4 = 23 (uploaded 10) | preview | `ce4ff5d2…` = live Neon | restored, passed |
| Previously pruned | `12515832` | `bundle-2026-6ef2d263737035c91e80eb9f40c900e3` | `resume_v1` | 18 + 1 + 5 = 24 (uploaded 23) | preview, production | `43349ac3…` = prune export | restored, passed |
| Previously pruned | `2cdf8916` | `bundle-2026-3eb5ba3cd1a4a6987ed08de745358880` | `resume_v1` | 10 + 9 + 5 = 24 (uploaded 15) | preview, production | `6b52cdf0…` = prune export | restored, passed |
| Previously pruned | `d0272a48` | `bundle-2026-b90d191b8dfbcde394c4f617ec7ecced` | `core_v1` | 17 + 1 + 5 = 23 (uploaded 22) | preview, production | `e667c99c…` = prune export | restored, passed |
| Previously pruned | `58b22e1d` | `bundle-2026-a1e7ceddbea718565fb674183e0325bc` | `core_v1` | 5 + 13 + 4 = 22 (uploaded 9) | preview | `8a29de31…` = prune export | restored, passed |
| Previously pruned | `a45c8f0d` | `bundle-2026-851fdc60fa24a1ff2ac0ba543af2fdfb` | `core_v1` | 10 + 8 + 4 = 22 (uploaded 14) | preview | `58b86165…` = prune export | restored, passed |
| Previously pruned | `7a59b8a9` | `bundle-2026-c768a8208aa45ff7d38e257dd14055ec` | `resume_v1` | 18 + 1 + 4 = 23 (uploaded 22) | preview | `de7659e0…` = prune export | restored, passed |
| Previously pruned | `ac3d6668` | `bundle-2026-1e66fdd1eab306824d786f66a3bdd7a4` | `resume_v1` | 5 + 14 + 4 = 23 (uploaded 9) | preview | `f67efd9c…` = prune export | restored, passed |
| Previously pruned | `b1e0ac13` | `bundle-2026-1192a3ee0f6be2d2083bd08d711a8b48` | `charts_v1` | 10 + 9 + 4 = 23 (uploaded 14) | preview | `2ea2b95b…` = prune export | restored, passed |

Totals: `10` bundles, `14` bindings, `118` unique blobs (`46,551,161 B`), `162` objects.

## Step 1.3 readiness

All `27` inventory runs:

| Group | Runs | Status |
|---|---|---|
| Archived and restored | `10` | Done (this step and the pilot) |
| Unreleased local bundle | `1` | Excluded by decision D3 |
| Neon-only, no prepared artifacts | `3` | Hold `5` Neon rows blocked from pruning |
| Pruned with a CSV row export only | `2` | Not archivable as bundles |
| Metadata-only, irrecoverable | `11` | No data to archive |

Step 1.3 still needs a documented disposition list for every retained release and owner decisions for the Neon-only class (can it be rebuilt, or kept in Neon) and the CSV-export class (accept as the record, or re-derive).

## Evidence files

All under `session_logs/2026-12-21/`, secret-scanned clean (no `.env` values, account IDs, endpoints, lake bucket names, `/Users/`, `/Volumes/` or URLs; `assert_sanitized_inventory_json` passed on each).

- `n1d-04c-canonical-backfill-remaining-dryrun-receipt.json`, `-identity-tables.json`, `-local-rehearsal.json`
- `n1d-04c-canonical-backfill-remaining-write-receipt-<run8>.json` (nine), `-rerun-receipt.json`
- `n1d-04c-canonical-backfill-remaining-snapshots.json` (`T0` to `T9`, `Tfinal`), `-readback-rehash.json`, `-equivalence-matrix.json`
