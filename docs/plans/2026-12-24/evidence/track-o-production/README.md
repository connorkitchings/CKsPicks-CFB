# Track O Production projection (G3): evidence

Run 2026-12-24 local (2026-12-25 UTC) from a clean checkout of `6eb6dc54`, the commit that passed independent review. No score or grade value appears here.

| Step | Result | Receipt |
|---|---|---|
| `make check` on the reviewed code | 6,549 passed, 21 skipped, web checks passed | |
| Weekly workflows | None queued or running before the run and again immediately before the load | |
| Fresh R2 download and offline check (no R2 write) | 39 objects, 74,802,195 bytes; sequence-6 baseline and sequence-8 target verify, including a disposable PostgreSQL rebuild | [check](check.json) |
| Preflight (read only) | Role `cks_prod_pipeline` without database CREATE; pinned target; expected active release; serving digest equal to the Track L G3 value; head 6, 91,567 events, every stored row and header equal to the ledger; only 0031; capacity passes | [preflight](preflight.json) |
| Load | Manifests 7 and 8, 11,248 events, one attempt | [intent](load-intent.json), [attempt](load-attempt-1.json), [load](loaded.json) |
| Verify (new process) | Every stored event and manifest header equals the ledger, read from the tables and not the 0031 views; counts and provenance match the R2 rebuild | [verify](verified.json) |
| Repeat load | 0 added | [repeat](repeat.json) |
| Public `/api/health` | Identical before and after apart from latency | [before](health-before.json), [after](health-after.json) |

Head 8 `b2b88fd9...1dac`, 102,815 events (2,386 results, 8,862 grades), content hash `a2974a96...0bb47c`. The database grew by 15,581,184 bytes, from 547,110,912 to 562,692,096. All databases on the branch total 586,170,368 bytes against the 2,147,483,648 byte ceiling. Serving and activation digest unchanged.

## Preview identity, resolved first

The Preview target digest `8e2305803e6afad387be99bfe60209407a2fb1f10c5ccce5411313d077c9126f` recorded at the Preview preflight matches the repository's separately kept Preview URL, and the owner confirmed it independently in the Neon console (hostname with database `neondb`). It is now pinned in code beside the Production digest and enforced by both Preview history tools and, in a change made and reviewed after the load, by `migrate_db.py --preview-history-only`. The ordinary migration path (neither history option) has no target check, as before.

## Review

The first review found no blockers. Three gates without a failing test, non-atomic receipt writes and a second ledger read after verification were fixed; the second review found no blockers, and its two missing tests were added.

## Open

- Named pipes, sockets and device files in a downloaded ledger directory are ignored; they are never read.
- A release activated during a load would leave correct rows without a `loaded` receipt.
- `history_production.py --load` and `--verify` are pinned to sequence 6 and now refuse. Use `history_production_outcomes.py`.
- **The 0031 view defects block every consumer of outcome data** ([proposal](../../step15-track-o-view-defects-proposal.md)).
