# Step 1.5 Track L archive and recovery

Stage 5 committed six manifests under `archives/game-history/v1/ledger/`. The verified head is `7e4966543e25287c9f026724d2c36431dc1dac31de257284914a06ddcba29861`. The ledger occupies 64,504,174 bytes of the 167,772,160-byte cap (38.45%). The two preflight objects are separate from the ledger budget.

- [Source digests](source-digests.json) match the A4 streams. The final merge is the union of the prior merge and the Neon stream. [Batches](batches.json) retain one manifest per event type in canonical order. [Objects](objects.json) records every byte count and SHA-256.
- [Archive receipt](archive.json) records the exact unlocked HTTP 412 and locked-prefix rejection, independent readback and idempotent rerun. [Bucket snapshots](snapshot-summary.json) show 460 to 494 objects, 34 additions including the two probes, zero changes to existing objects and zero incomplete uploads. The final snapshot matches the rerun.
- [Two fresh R2 restores](rebuilds.json) reproduced all 91,567 events with matching hashes. Local database rebuilds took 25.47 and 25.41 seconds, excluding network transfer. Both verified all three legacy table digests and the four counts, the 87 activation records, 4 release rows, 1 policy row and 60 dispositions. The [nine pinned exceptions](bundle-exceptions.json) match the independently inspected R2 registrations and manifest digests. The three unverified publication entries retain their recorded status.
- [Preview preflight](preview-preflight.json) confirms matching database targets, exact migration history through 0030 and one pending migration. PostgreSQL rejected schema creation with insufficient privilege. The follow-up read confirmed that 0031 remains pending, the schema is absent and the Preview migrator lacks database CREATE. This records the initial attempt before owner provisioning.

## Recovery and next action

For each run use a new private scratch directory. Run `scripts/ops/history_dry_run.py --stage sources` with `archive-read` and an empty output path named `sources` beneath the scratch root. Use `scripts/ops/history_ledger.py --root <scratch> --inspect` and `--download <scratch>/ledger` in separate archive-read processes. Run `--rebuild <scratch>/ledger` with the same root in the offline scope. Compare the resulting head and content hash with the two recorded restores. Use the repository's scoped wrapper and verify that each process uses the current checkout's source tree.

The owner provisioned the empty `history` schema owned by `cks_preview_migrator` on the verified Preview branch. The migration guard checks ownership and emptiness inside the transaction. This avoids a database-wide grant. The Preview-only runner verifies this prerequisite, skips the already satisfied schema creation statement and applies the rest of 0031 under its original checksum. PostgreSQL checks database CREATE even for `CREATE SCHEMA IF NOT EXISTS`. The disposable regression test confirmed the restricted role can complete this path and rejects nonempty schemas.

## Stage 6 and G3 decision

The owner confirmed the empty schema on Preview. Both scoped roles matched the previous database identity and the serving metadata digest matched the baseline. The guarded migration applied only 0031. The [Preview receipt](preview-load.json) records all six committed manifests and 91,567 events. The load and a separate read-only connection verified the ledger head, ordered hash, persisted payloads, manifest headers and event counts. The second load added zero rows. The pipeline role has SELECT and INSERT on the two history tables, the required triggers are enabled and the web group lacks history schema usage. Serving and activation metadata matched the initial digest.

Preview grew from 454,705,152 to 556,367,872 bytes. The two history tables including indexes and TOAST occupy 101,572,608 bytes. The measured growth of 101,662,720 bytes would bring the last observed Production size of 445,440,000 bytes to approximately 547 MB. Refresh the capacity check before any Production migration. The main migration risk is schema ownership and the main load risk is a partial chain after a connection failure.

### Recommended Production procedure after explicit G3 approval

1. Bind the approval to migration 0031 and the six-manifest head above. Verify Production endpoint, roles, checksums, current size and available capacity. Check the owner can create the schema. Stop on unexpected pending migrations or a conflicting schema.
2. Use a fresh archive-read download and verify it against the archived object set and the two recovery receipts. Keep archive credentials outside the database processes.
3. Use the Production owner wrapper and the supported migration CLI. Enforce the same single-migration restriction inside the transaction with a separately reviewed Production target guard. The existing Preview flag is branch-specific. Verify the migration ledger, triggers and permissions before loading.
4. Use the Production pipeline role and the verified local chain. Compare the pre-load serving metadata and activation digest to the post-load digest. Verify all six manifests, the stored event bodies and the projection hash, then repeat the load and confirm zero additions.
5. On a failed migration, verify rollback before retrying. On a failed load, read the committed head and reconcile its full prefix against R2. Resume only from a verified ancestor. Stop on drift or a fork and preserve the evidence.

Track O requires separate outcome read and archive approvals. Track W follows coverage certification and the website gate. The 56 freeze attestations remain unverified, 2026 population coverage stays incomplete and historical quote ingestion remains undecided.
