# Track O G4b: ledger append evidence

Run 2026-12-24 from a clean checkout of `1ca0a3db`, the commit that passed independent review. No score, grade value or result distribution appears here.

| Step | Result | Receipt |
|---|---|---|
| Retained G4a material against committed evidence (offline) | Seven objects, event stream, original and new head match | [check](check.json) |
| `make check` on the reviewed commit | 6,452 passed, 21 skipped, web checks passed | |
| Bucket before | 494 objects, 40 under `archives/game-history/v1/`, 0 multipart uploads | [summary](snapshot-summary.json) |
| Append | 7 created, each confirmed locked; 14 write requests (7 creates, 7 rejected lock checks); head sequence 8 | [receipt](append-final-1.json), [locks](lock-receipts.json) |
| Rerun | 0 created, 0 write requests | [receipt](append-final-2.json) |
| Bucket comparison | Exactly the 7 approved keys added; none changed or removed; rerun identical; 501 objects | [comparison](snapshot-compare.json) |
| Readback | 39 ledger objects, 74,802,195 bytes, new objects byte-identical | [readback](readback.json) |
| Rebuild from the downloaded ledger in disposable PostgreSQL | 102,815 events, head 8, content hash `a2974a96...0bb47c`, repeat load added nothing | [rebuild](rebuild.json) |
| Separate check without project code | Same counts, bytes, chain and head | [independent check](independent-check.json) |

The 40 objects present before the write are the 32 ledger objects, the Track L probe object and the 7 objects of the preserved legacy forecast export under `sources/`.

## What this run does not prove

- **Conditional creation was not re-proven on the live bucket.** A locked key answers 409 before `If-None-Match` is evaluated, and a fresh probe would have written outside the seven approved keys. Every create sent `If-None-Match: *`; the proof that R2 honours it is the [Track L G2 receipt](../../../2026-12-23/evidence/track-l-g2/archive.json).
- Lock protection was confirmed on each new object after it was created, not before the first create.
- Interruption and recovery were tested against the fake R2 only. The live run was not interrupted.

## Provenance distinctions carried into the ledger

| Events | Count |
|---|---:|
| Grades, legacy family, publication `NOT_VERIFIED` (includes the reconstructed 2025 forecasts) | 6,234 |
| Grades, release family, `ORIGINAL_PUBLISHED` (2026) | 2,628 |
| Results: lake / legacy / release | 934 / 1,123 / 329 |
| Results with completion stated by the source / inferred from points | 1,263 / 1,123 |

Grading versions stay separate; counts are in [rebuild](rebuild.json). Nothing was upgraded.

## Scratch

The G4a private directory was deleted after the checks above, after confirming its owner, mode, contents and the two digests. The G4b run directory, which holds a copy of the ledger and the seven objects, is retained outside the repository.
