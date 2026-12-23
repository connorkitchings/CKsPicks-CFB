# Actions artifact live preservation in R2

- **Date:** 2026-12-23
- **Baseline:** local `dev` at `ea27d44c`, worktree branch `connor/actions-artifact-live-write`. No tracked code changed.
- **Authorization:** the owner authorized the live write of the 23 `weekly-season-update.yml` artifact ZIPs plus `provenance.json` under `archives/actions-artifacts/v1/`, with readback, restore rehearsal and idempotency checks, under the [preservation contract](../../docs/plans/2026-12-23/actions-artifact-preservation.md). Not authorized and not done: any ZIP content inspection, any other R2 write, deletion, pushes.
- **Lock rule (as confirmed by the owner):** prefix-scoped fixed-term Bucket Lock on `archives/actions-artifacts/v1/`, term 1 year, enabled immediately before the write. The term is the owner's statement, not something the probe can show.

## Result

24 blobs, the sentinel, `manifest.json` and `manifest.sha256` (27 objects) are preserved under `archives/actions-artifacts/v1/weekly-season-update-2026-12-23/`. Manifest SHA-256: `9345b69fc736aaa702d3859daa431027c2815f44d2b97673e3920c2cd083f97a`.

| Check | Result |
|---|---|
| Source before the write | 24 files: SHA-256, size, mode and mtime recorded; each equal to the API digest, `provenance.json` and the committed evidence |
| Dry run | 24 files, 0 mismatches, same manifest SHA-256 |
| Lock probe | `locked`: a create-only re-put of the sentinel was refused, after the sentinel was written and before any blob |
| First run | sentinel, 24 blobs, manifest and commit marker all `created` |
| Readback (reader credentials) | 24 of 24 blobs verified, 24 files, exact 27-key set, manifest SHA-256 equal |
| Restore rehearsal into an empty directory | 24 files restored; same relative paths, SHA-256 and size as the local copies for all 24 |
| Rerun, same command | 0 created; sentinel, 24 blobs, manifest and marker all `verified_existing`; probe `locked`; same manifest SHA-256 |
| Source after the run | all 24 files unchanged: SHA-256, size, mode and mtime |

## Bucket snapshots (key, size, ETag, LastModified)

| Snapshot | When | Objects | Under `archives/actions-artifacts/v1/` | `season-releases/v1/` | `serving-row-exports/v1/` | Incomplete multipart uploads |
|---|---|---|---|---|---|---|
| S0 | before the write | 426 | 0 | 162 | 60 | 0 |
| S1 | after the first run | 453 | 27, exactly the planned keys | 162 | 60 | 0 |
| S2 | after the rerun | 453 | 27 | 162 | 60 | 0 |

S1 equals S2 for all 453 objects, and every object outside the new prefix is identical in S0, S1 and S2.

## Sanitization

Every receipt and snapshot JSON was scanned for the `CFB_R2_*` values from `.env`, `/Users/`, `/Volumes/`, `http://`, `https://` and `r2.cloudflarestorage`: no hits. The CLI's own sanitization check also ran.

## Residual risk

The ZIP contents were never opened, scanned or inspected; only bytes were hashed. The fixed-term lock keeps retention reversible once content inspection is authorized.

## Evidence digests (SHA-256)

| File | Digest |
|---|---|
| `05-actions-artifact-write-receipt.json` | `64c348aa5a5bb11cc25a58a9f35751a5c3a14f3cf8f64a67b260121e17e6afa5` |
| `05-actions-artifact-rerun-receipt.json` | `7c858165d68ae761d35e0c1fade1b5b4370de34bbd3d72bdc06c55bb715feba2` |
| `05-actions-artifact-verify-receipt.json` | `75796c358d8648a8841814ce23802a633c9be0dc6ff6bd9692d809c0b60b2a51` |
| `05-actions-artifact-snapshots.json` | `7c396fab5d5581e558b2d0239da08c4f35dd517c0991b89923be5a031b78c998` |
| `05-actions-artifact-restore-comparison.json` | `83d39ee753131dcce98fd8b752344d00474b71c87eb509860f4b478549541ec6` |
| `05-actions-artifact-source-before-after.json` | `9f42d8a3c9dfd22821e49c5415f7f4ca6cc10bde0abe0da40df60bf085cd501d` |

The temporary restored copy was deleted from the session scratchpad after the comparison passed. Nothing in R2 was deleted, and the local copies are retained and read-only.

## Next

Step 1.5 planning (owner review of the corrected coverage report first).
