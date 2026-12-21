# Session: N1d Phase 2 Permanent Canonical Retention Configuration

## TL;DR

- **Worked On:** Recorded the owner-applied permanent Indefinite Bucket Lock on `cks-picks-cfb-archive` (`canonical-season-releases-v1-indefinite` scoped strictly to `archives/season-releases/v1/`), verified canonical namespace emptiness and zero incomplete multipart uploads bucket-wide via read-only `CFB_R2_ARCHIVE_READ_*` credentials, and closed Phase 2 of the `N1d` contract.
- **Outcome:** Phase 2 is **Complete**. Permanent Indefinite Bucket Lock (`canonical-season-releases-v1-indefinite`) is enabled on `archives/season-releases/v1/`, the `64 MiB` single-part-only canonical write safeguard (`413a8293`) is implemented and validated, the temporary `n1d-temp-rehearsal-lock-1d` rule is removed with `0` incomplete multipart uploads remaining bucket-wide, and `archives/season-releases/v1` is confirmed empty (`CANONICAL_EMPTY=True`).
- **Plan Contract:** [`docs/plans/2026-12-20/n1d-historical-backfill.md`](../../docs/plans/2026-12-20/n1d-historical-backfill.md)
- **Phase 2 Rehearsal Receipt:** [`session_logs/2026-12-20/n1d-03-bucket-lock-rehearsal-receipt.json`](n1d-03-bucket-lock-rehearsal-receipt.json) (`sha256=adbeff5819002601c6876fc8dd50d515dca653a3ad1be2200151f0351f67d29e`, secret-scanned clean)
- **Approval / Status:** Phase 2 `Complete` (2026-12-21); Phase 3 read-only dry run recorded in [`session_logs/2026-12-21/n1d-04a-canonical-backfill-dryrun.md`](../2026-12-21/n1d-04a-canonical-backfill-dryrun.md); Phase 3 canonical backfill writes remain separately gated.
- **Blockers:** `None`
- **Next:** Owner reviews the Phase 3 read-only dry-run report and explicitly authorizes Phase 3 canonical backfill (recommended pilot-first: `season-2026-85c47f754f2351405181a679`, then remaining 9 eligible bundles).

**tags:** ["infrastructure", "archive", "r2", "bucket-lock", "retention", "n1d"]

## Verified Permanent Retention Configuration (Non-Secret Evidence)

| Setting | Verified Value |
|---|---|
| Bucket | `cks-picks-cfb-archive` |
| Permanent Bucket Lock rule name | `canonical-season-releases-v1-indefinite` |
| Scoped prefix | `archives/season-releases/v1/` *(strictly prefix-scoped; `rehearsal/` stays unlocked)* |
| Retention mode | `Indefinite` |
| Rule status | `Enabled` (owner-configured and confirmed 2026-12-21) |
| Temporary rehearsal lock rule (`n1d-temp-rehearsal-lock-1d` on `rehearsal-locked/n1b/`) | Removed and verified (`412 PreconditionFailed` on existing sentinel, `413a8293`) |
| Lifecycle rule: `AbortIncompleteMultipartUpload` | `7 days` active (owner-verified 2026-12-21; note: never relied on to override Indefinite Bucket Lock because canonical writes are structurally single-part-only at `<= 64 MiB`) |
| Lifecycle expiration/deletion rules on `archives/season-releases/v1/` | `None` (`0` rules; owner-verified 2026-12-21) |
| Canonical namespace pre-Phase-3 state (`CFB_R2_ARCHIVE_READ_*`) | Empty (`CANONICAL_EMPTY: True`, `0` objects, `0` incomplete multipart uploads bucket-wide) |
| Canonical single-part-only transport guard | Implemented at `413a8293` (`CANONICAL_MAX_SINGLE_PART_BLOB_BYTES = 64 MiB`, multipart structurally prohibited in `mode="canonical"`, whole-bundle pre-upload validation in `builder.py`) |

## Phase 2 Acceptance Evidence Chain

1. **Bucket Lock `409` rehearsal pass:** [`n1d-03-bucket-lock-rehearsal-receipt.json`](n1d-03-bucket-lock-rehearsal-receipt.json) (`sha256=adbeff58...`, `overall_passed=true`, `13/13` unlocked checks + amended `bucket_lock_409_experiment` proving live `409 ObjectLockedByBucketPolicy` on single-part and multipart overwrites, independent byte-identity preservation, explicit abort attempt, and truthful unresolved abort metrics; chronicle in [`session_logs/2026-12-21/n1d-03a-bucket-lock-rehearsal.md`](../2026-12-21/n1d-03a-bucket-lock-rehearsal.md)).
2. **Elimination of locked-multipart cleanup risk:** `64 MiB` fail-closed single-part-only canonical policy + scoped abort of all `5/5` temporary rehearsal incomplete multipart uploads (`0` remaining bucket-wide; [`session_logs/2026-12-21/n1d-03b-single-part-canonical-and-cleanup.md`](../2026-12-21/n1d-03b-single-part-canonical-and-cleanup.md)).
3. **Permanent canonical lock activation:** Owner applied `canonical-season-releases-v1-indefinite` on `archives/season-releases/v1/` and read-only verification confirmed `CANONICAL_EMPTY=True` and `0` incomplete multipart uploads bucket-wide on `2026-12-21T15:07Z`.

## Governance Reminder

- Under Cloudflare R2 Bucket Lock, no S3 API token (`CFB_R2_ARCHIVE_WRITE_*` included) can overwrite or delete committed objects under `archives/season-releases/v1/`, and the bucket cannot be emptied or deleted while the lock rule exists.
- Removing or altering `canonical-season-releases-v1-indefinite` is an owner-only Cloudflare control-plane governance action that must be logged in `docs/decisions/decision_log.md`.
