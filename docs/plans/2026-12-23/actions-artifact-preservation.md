# Actions artifact R2 preservation contract

- **Status:** Gates 1-8 done 2026-12-23. 24 blobs, sentinel, manifest and marker are preserved in R2 (manifest SHA-256 `9345b69fc736aaa702d3859daa431027c2815f44d2b97673e3920c2cd083f97a`), readback, restore rehearsal and idempotent rerun verified. Evidence: `session_logs/2026-12-23/05-actions-artifact-live-preservation.md`. Lock: fixed term, 1 year, owner-confirmed. ZIP content remains uninspected.
- **Date:** 2026-12-23
- **Baseline:** local `dev` at `dcdbeaad`
- **Template:** the serving-export preservation design (contract E3, Phase 0a and 0b) in the [Step 1.4 contract](../2026-12-21/game-coverage-inventory.md).
- **Authority:** owner approval of 2026-12-23 (durable R2 preservation, create-only writes, verified readback, restore rehearsal, fixed-term lock).

## 1. Why

GitHub is expiring the 23 raw `weekly-season-update.yml` artifact ZIPs (38,513 bytes in total, 849 to 4,475 bytes each). They exist only in the local backup `artifacts/backups/actions-artifacts/weekly-season-update/2026-12-23/` (23 files named `<artifact_id>.zip` plus `provenance.json`). Digest evidence is committed in `evidence/actions-artifacts-preservation.json`.

## 2. Hard rules

- ZIP contents are **never opened or inspected**: no `zipfile`, no content scan. The tooling only hashes bytes. A test enforces that the new module and CLI do not import `zipfile`.
- Original bytes are stored uncompressed, with content type `application/zip`. Nothing is modified, renamed or re-encoded.
- Writes are create-only (`IfNoneMatch="*"`), single-part, and use the `archive-write` credential scope. Verification uses `archive-read`.
- Local copies stay in place and read-only.
- `provenance.json` is a JSON text file written by us, not a ZIP. It is scanned for secrets and local paths before it is stored immutably.
- Existing serving-export callers keep working: the old `*_serving_export_*` store methods remain as aliases of the generic raw-object methods.

## 3. Target layout

Prefix `archives/actions-artifacts/v1/`, export id `weekly-season-update-2026-12-23`:

| Key (relative to prefix) | Content |
|---|---|
| `<export_id>/_lock_sentinel.json` | Written first. Proves the lock at runtime. |
| `<export_id>/blobs/sha256/<digest>` | The 23 ZIPs' original bytes and `provenance.json` (via `blob_key()`). |
| `<export_id>/manifest.json` | Schema `actions_artifact_manifest_v1`, canonical JSON, no timestamps. |
| `<export_id>/manifest.sha256` | Commit marker, written last. |

Manifest, per file: artifact ID, name, run ID, `head_sha`, `expires_at`, API digest, SHA-256, size, `blob_key`. Digest provenance: the committed evidence file pinned by its SHA-256, and the local `provenance.json` SHA-256.

## 4. Retention

The owner adds a prefix-scoped **fixed-term** R2 Bucket Lock rule on `archives/actions-artifacts/v1/`. Proposed term: 1 year, set by the owner, revisited when content inspection is authorized. The sentinel probe (`409` means locked) proves the lock at runtime; an `unlocked` result aborts after the sentinel is written.

**Residual risk.** ZIP content is unverified, so it might contain material that should not be kept indefinitely. A fixed-term lock keeps that decision reversible. An indefinite lock is not requested.

## 5. Offline preflight

1. The exact file set is 23 `<artifact_id>.zip` plus `provenance.json`; an extra or missing file fails.
2. Each ZIP's SHA-256 and size equal the API digest, the `provenance.json` entry and the committed evidence.
3. `provenance.json` passes the sensitive-content scan.

The CLI is `scripts/ops/preserve_actions_artifacts.py --source-dir <dir>`. It defaults to `--dry-run` (no network). Other modes: `--confirm-actions-artifact-write`, `--verify-only`, `--restore-rehearsal DIR`.

## 6. Gates, in order

1. Offline tooling and tests (this session).
2. Owner adds the fixed-term lock rule.
3. Owner authorizes the live write.
4. Write (`archive-write`).
5. Independent readback (`archive-read`): re-download, re-hash, exact key set.
6. Restore rehearsal into an empty directory: byte-identical to the local copies.
7. Idempotent rerun: everything reports `verified_existing`.
8. Record the evidence.

This session stops after gate 1.
