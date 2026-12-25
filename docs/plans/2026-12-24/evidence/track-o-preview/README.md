# Track O Preview projection: evidence

Run 2026-12-24 from a clean checkout of `2b9a95c1`, the commit that passed independent review. Preview only. No score or grade value appears here.

| Step | Result | Receipt |
|---|---|---|
| `make check` on the reviewed commit | 6,476 passed, 21 skipped, web checks passed | |
| Fresh R2 download and offline check (no R2 write) | 39 objects, 74,802,195 bytes; sequence-6 baseline and sequence-8 target verify, including a disposable PostgreSQL rebuild | [check](check.json) |
| Preflight (read only) | Role `cks_preview_pipeline` without database CREATE; serving digest equal to the sequence-6 value; head 6, 91,567 events, baseline hash; only 0031; capacity passes | [preflight](preflight.json) |
| Load | Manifests 7 and 8, 11,248 events; serving digest unchanged | [receipt](loaded.json) |
| Verify (new process) | Every stored event and manifest header equals the ledger, read from the tables and not the 0031 views; counts and provenance match the R2 rebuild | [verify](verified.json) |
| Repeat load | 0 added | [repeat](repeat.json) |

Head 8 `b2b88fd9...1dac`, 102,815 events, content hash `a2974a96...0bb47c`. The database grew by 15,581,184 bytes, from 556,367,872 to 571,949,056. All databases on the branch total 595,427,328 bytes against the 2,147,483,648 byte ceiling.

## Database identity

The private receipt that pinned the Preview target at the sequence-6 load no longer exists. Identity rested on: the `cks_preview_pipeline` login, the serving metadata digest committed at that load (different from Production's), a target digest different from Production's, and the Keychain entry that supplies the URL. These would not tell Preview apart from a branch cloned from it.

## Review findings to fix before Production

None allowed a wrong write here.

1. The URL guard accepts a multi-host URL, a non-default port and `sslmode=disable`. Production's existing guard is stricter; keep it.
2. A malformed URL can write part of the password to the private `error.log`. A well-formed Keychain URL does not trigger it.
3. After an interruption between commit and receipt, the load receipt reports zero events added. Use the preflight and verify counts.
4. Several gates have no committed negative test, including the stage-scope check.

## Retention

The G4b run directory and this run's private directory (which holds a copy of the ledger) are retained until the Production projection is verified.
