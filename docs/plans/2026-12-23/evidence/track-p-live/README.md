# Track P live preservation evidence (2026-12-23)

Legacy forecasts held only in Production Neon are preserved in R2 under `archives/game-history/v1/sources/legacy-neon-forecasts/` as export `legacy-neon-forecasts-d7f291aa5816be0a` (manifest SHA-256 `d321bd5c0da362909be5992b19e1fce5ac9677cb210cbe5f23b4e87509054c99`). Authorization: owner approval of G1 with an Indefinite Bucket Lock confirmed on `archives/game-history/v1/` (O3). Only that prefix was written. The run is outcome-blind: no grade, result or outcome table was read.

## Result

| Check | Result |
|---|---|
| Preflight (offline) | 4 blobs, 7 planned keys, 1,965,875 bytes |
| Lock probe | `locked` after the sentinel and before any blob |
| First write | sentinel, 4 blobs, manifest and commit marker `created` (7 objects) |
| Bucket snapshots | S0 453 objects, S1 460, S2 460. S0 to S1 adds exactly the 7 planned keys; nothing removed or changed; S1 equals S2 |
| Readback (`--verify`, reader credentials) | 4 of 4 blobs and the exact 7-key set verified against the local copy |
| Restore from R2 into an empty directory | byte-identical to the local copy (excluding the local receipt) |
| Stdlib-only verifier on the restored copy | digests, sizes, row counts and all four independent counts reproduced; `ok: true` |
| Disposable PostgreSQL restore | re-exported COPY digests equal the manifest digests; four counts equal |
| Neon re-query (read-only) | new export is byte-identical to the archived one; Neon write counters unchanged |
| Idempotent rerun | 0 created; sentinel, 4 blobs, manifest and marker `verified_existing`; probe `locked` |
| Local copy | `artifacts/backups/legacy-neon-forecasts/<export_id>/` (gitignored), read-only; SHA-256, size, mode and mtime unchanged before and after |

Counts (reproduced by the stdlib verifier): 272 `prediction_runs`, 3,632 `predictions`, 1,177 `games` in scope, 1,177 distinct games (794 in 2025, 383 in 2026).

## Known limits

- **Unchecked population split.** The 746-game total of `TW-V2-2025` is confirmed. The 714 FBS-vs-FBS plus 32 FBS-vs-FCS split was not checked, because no classification file was supplied to discovery. The `v4-locked-test-replay-20260909b` total of 762 is confirmed; the contract gives it no split.
- **Missing legacy standard deviations, not missing forecasts.** Every run group has point forecasts (`predicted_spread` and `predicted_total`) for every row. The standard deviations (`predicted_spread_std_dev`, `predicted_total_std_dev`) are absent for the three 2025 groups (`TW-V2-2025`, `v4-locked-test-replay-20260909b`, `week0-2026-v4-strict-20260818-r2`) and for the 2026 rows of `week0-2026-v4-strict-20260818-r2`. Their "0 targets" means missing uncertainty estimates only; they are preserved forecasts and must not be counted as missing. `stdlib-verifier-report.json` reports point-forecast and uncertainty presence separately per group.
- The multipart-upload count was obtained with `ListMultipartUploads` on the reader client and was 0 in S0.

## Sanitization

Every JSON here was scanned for the `CFB_R2_*` and database values from `.env`, `/Users/`, `/Volumes/`, `http://`, `https://`, `r2.cloudflarestorage` and database URL schemes: no hits.

## Evidence digests (SHA-256)

| File | Digest |
|---|---|
| `checks.json` | `eb651563b20e572b8a26c417e60ea809219782c593f3c680a609d459ecec6f79` |
| `diff-S0-S1.json` | `9bd6c94dd3ed7ee3cdf92606ca0c039768c91a6baff14338a1f167b4b398c338` |
| `diff-S1-S2.json` | `a8a734cb219cab2f86cf4d28466411655018ef6579be1d804b38418e270e26c7` |
| `pg-restore-comparison.json` | `f09c2dd7bc7e2fb46779e2f98d426d8a8e948417bb7c71ff1b039b058e54619e` |
| `r2-restore-report.json` | `5879a43730331301b3017890f8a3b746ecd710de80cb8cfc535b81a450107453` |
| `rerun-receipt.json` | `34a47a7f6d2a233a3bb812f0a640fddbe88a28124b6e51543a5e06de8c42afa7` |
| `S0.json` | `e144a99e817828cd4c667a957ff5c99b7db643c53a9e2a134f6012fdd9bf3c80` |
| `S1.json` | `11eace6707108318f9a4f5c3ab4d3615613b968309ab9bb851c3e415968a8757` |
| `S2.json` | `9d670081fdd72cab068883105bbf81d191e0a1a67310fa78e76e8fe6335df7c8` |
| `stdlib-verifier-report.json` | `4ee7f04411f2ccbdf0f4b2b2b9715f631485ca631c28da61ab2d7c32bee74e4c` |
| `verify-receipt.json` | `cd8b9dc6b27ee8dfcf4a34eedc7c6de7fcdc15daf4fe609b171cd86291918e90` |
| `write-receipt.json` | `40d1bb210a88b30cc5b6187b9ce1b0c547eb4230e96409d093bb51b5ba43ab82` |
