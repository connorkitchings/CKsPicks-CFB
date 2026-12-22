# N1d-08: live preservation of the 2026-12-13 serving-row export

- **Date:** 2026-12-22
- **Baseline:** local `dev` at `413497d7`, run from worktree branch `connor/phase0b-live-write`. No tracked code changed.
- **Authorization:** the owner authorized one live write: the 57-file export `artifacts/season/2026/prune-2026-12-13/` into `cks-picks-cfb-archive` under `archives/serving-row-exports/v1/`. Not authorized and not done: Neon access, any other R2 write, retention changes, pruning, V6 changes, deployment and pushes.
- **Cloudflare rule (as confirmed by the owner):** Bucket Lock rule `serving-row-exports-v1-indefinite`, prefix `archives/serving-row-exports/v1/`, retention Indefinite, status Enabled.

## Result

The export is preserved: 60 objects (57 unique blobs, `_lock_sentinel.json`, `manifest.json`, `manifest.sha256`) under `archives/serving-row-exports/v1/prune-2026-12-13/`. Manifest SHA-256: `03587bd58d8faa16ce2511244b072c1a028b32283cb520dda2e0f6536382ed53`.

| Check | Result |
|---|---|
| Pin files | inventory `d5ff01cb…0aa00c` and integrity `ae0208d3…354b46` re-hashed equal to the CLI defaults |
| Dry run before the write | manifest `03587bd5…ed53`, 60 planned keys, 52 committed plus 5 baseline files, scan clean |
| Credential and target check | both configs target `cks-picks-cfb-archive` and prefix `archives/serving-row-exports/v1`; access keys differ; pair validated; bucket is not a lake bucket; multipart off; cap 67,108,864 B |
| Lock probe | `locked`, meaning a create-only re-put of the sentinel returned `409 ObjectLockedByBucketPolicy`. It ran after the sentinel was written and before any blob, manifest or commit marker |
| First run | sentinel `created`, 57 blobs `created` (0 existing), `manifest.json` `created`, `manifest.sha256` `created` |
| Readback (reader credentials) | 57 of 57 blobs verified, 57 files verified, exact 60-key set, manifest SHA-256 equal |
| Restore into a scratchpad directory | 57 files restored; independent comparison against the source: same 57 relative paths, SHA-256 and size equal for all, CSV data-row counts equal (526,043 data rows over 52 CSVs); equal to both pin files (0 mismatches) |
| Rerun, same command | 0 created, sentinel, 57 blobs, manifest and marker all `verified_existing`, probe `locked`, same manifest SHA-256, second restore equal to source |
| `--verify-only` with reader credentials | passed: 57 blobs, 57 files, 60 keys, same manifest SHA-256 |
| Original export | all 57 files unchanged: SHA-256, size and mtime equal before and after |
| Bucket snapshots | see below |

## Bucket snapshots

| Snapshot | When | Canonical `archives/season-releases/v1/` | Export prefix | Other keys | Incomplete multipart uploads |
|---|---|---|---|---|---|
| S0 | before the write | 162, equal to T9 | 0 | 204 | 0 |
| S1 | after the first run | 162, equal to T9 | 60, exactly the planned keys | 204 | 0 |
| S2 | after the rerun | 162, equal to T9 | 60 | 204 | 0 |

T9 is the final canonical snapshot in `session_logs/2026-12-21/n1d-04c-canonical-backfill-remaining-snapshots.json`. Comparison covers key, size, ETag and LastModified. The 204 other keys are rehearsal objects (`rehearsal/` and `rehearsal-locked/`); they are identical in S0, S1 and S2. S1 equals S2 for all 426 objects (ETag, LastModified and size), so the rerun changed nothing. The bucket total is 426, not 222, because of the rehearsal objects.

## Sanitization

Every receipt and snapshot JSON was scanned for the secret and access key values, account IDs, endpoints and lake bucket names from `.env`, plus `/Users/`, `/Volumes/`, `http://`, `https://` and `r2.cloudflarestorage`. No hits. The CLI's own sanitization check also ran on each receipt. Snapshot evidence keeps keys, sizes, ETags and LastModified only.

## Environment isolation caveat

Commands were launched with a minimal environment (read steps only `CFB_R2_ARCHIVE_READ_*`; write steps added `CFB_R2_ARCHIVE_WRITE_*` and the lake bucket names). However, importing `cks_picks_cfb` runs a dotenv load (`src/cks_picks_cfb/data/base.py`) that pulls the repo `.env` into the process, including database variables, whichever variables the launcher passed. Nothing in this run connected to Neon or used any database variable. As a consequence the `--verify-only` and snapshot "read" runs proved read-only behavior by code path (`reader_from_env` only), not by an environment that lacked the write credentials. The earlier N1d session logs claim database variables were absent; that claim likely has the same gap. Follow-up: have the archive scripts import without the dotenv side effect, or run them with `.env` unreachable.

## Evidence files and digests (SHA-256)

| File | Digest |
|---|---|
| `n1d-08-serving-export-write-receipt.json` | `87cddc394f231f198f942d847a36d12f98f7dd92a07602a41037ff0838456441` |
| `n1d-08-serving-export-rerun-receipt.json` | `f59be81011832cb16136888b2c7262dd0984d231e39560d6826403ce40e3aae7` |
| `n1d-08-serving-export-verify-receipt.json` | `8427545b014b82990e0b40860d5e2f60bb1e24ef7a9724cd053adcbfe6977e6b` |
| `n1d-08-serving-export-snapshots.json` | `12328f6a0c19ec4ae3c398913f35a60cf6737e8a1a0931a6eff5f28a74972e5a` |
| `n1d-08-serving-export-restore-comparison.json` | `f566b799f0db81614ba74de0ab6ded3622ce78ec90111534db853dfc9db4d4af` |

The temporary restored copies were deleted from the session scratchpad after the comparison passed. Nothing in R2 was deleted and the original export was never touched.

## Next

Step 1.4 Phase 1 (offline, no access needed): `src/cks_picks_cfb/season/archive/coverage.py`, `scripts/ops/inventory_game_coverage.py`, and tests for identity and evidence-entry schema (R2), `NOT_VERIFIED` and `MISSING` semantics (R1), identity-keyed indicators (R4), and the outcome-blind guards and scanner. Phase 2 (read-only live inventory) still needs the section 10 access authorization.
