# Step 1.5 Track O: G4b approval request

Status (2026-12-24): **approved and executed** ([amendment A9](../2026-12-23/step15-game-history-ledger.md), [evidence](evidence/track-o-g4b/README.md)). The text below is the request as approved.

## Decision requested

Approve appending the seven objects below to the R2 game-history ledger, moving its head from sequence 6 to sequence 8. This covers 2,386 result records and 8,862 published grade records.

It does not cover a Neon load, migration 0032, any new read, a website change or a push.

## What the dry run found

| Check | Result |
|---|---|
| Two full passes | Byte-identical |
| Production size and write counters | Unchanged (547,110,912 bytes) |
| Held games (2026 Weeks 7 to 15, 446) and CFP games (8) | No outcome row returned |
| Result conflicts, cross-source disagreements, grade conflicts | 0 |
| Corrections | 0 |
| Grades unlinked to a forecast, or with missing fields | 0 |

### Results

| Season and group | Games | Result present | Sources holding it |
|---|---:|---:|---|
| 2025 FBS-vs-FBS regular | 762 | 762 | lake, legacy |
| 2025 FBS-vs-FBS postseason | 46 | 46 | lake only |
| 2025 FBS-vs-FCS regular | 126 | 126 | lake (all), legacy (32) |
| 2026 FBS-vs-FBS regular, Weeks 0 to 6 | 329 | 329 | release, legacy |

### Published grades (per game and target)

| Season and group | Spread | Total | Publication | Linked forecasts |
|---|---|---|---|---|
| 2025 FBS-vs-FBS regular | 762 of 762 | 762 of 762 | not verified | reconstructed |
| 2025 FBS-vs-FBS postseason | 0 of 46 found | 0 of 46 found | `NOT_VERIFIED` | no forecast |
| 2025 FBS-vs-FCS | 32 of 126 | 28 of 126 | not verified | reconstructed |
| 2026 Weeks 0 to 6 | 329 of 329 | 328 of 329 | published | original and reconstructed |

A cell that is not filled is `NOT_VERIFIED`, never "missing" or "ungraded": some eligible sources were not read.

- **2025 grades are legacy grades of reconstructed forecasts.** They must not be presented as a published 2025 record.
- **"Published" for 2026** means a retained, activated Production release carries the grade. It does not prove the grade was on the site before the game or has never changed.
- **Four records per 2026 release grade.** Each of the four retained releases has its own prediction run per week, so each game-target has four forecasts and four grade records. Their content agrees for all 657 game-targets.
- **Grading versions** stay separate (counts in [coverage](evidence/track-o-g4a/coverage.json)), including 24 `cfbd_retrospective` records.

## Gaps and unverified sources

| Not read | Effect |
|---|---|
| Archived release bundles (`finals`, `grades`) | Grades of releases pruned from Neon are not covered |
| Serving-row CSV export | Same |
| 2026 lake `game_outcomes` | 2026 results rest on Neon alone |
| 19 other lake versions | Not opened |
| Rows with a wrong release or run association | Excluded by the query and not counted |

**The 2025 lake object has no Production catalog row.** Its results rest on the pinned digest and two server-side dates before the cutoff: the `dev` push containing the pin (2026-10-06) and the object's R2 last-modified time (2026-09-06). It has no catalog `as_of`, so it can never order a correction.

**Legacy results** are marked `completion_basis: inferred_from_points`; that table has no completion column. No game relies on inferred completion alone.

## Exact proposed R2 objects

Under the game-history ledger prefix, all create-only. Current head: sequence 6, `7e4966543e25287c9f026724d2c36431dc1dac31de257284914a06ddcba29861`. New head: sequence 8, `b2b88fd93081f84f440e5beac7fa773532313c076abab6c21013c7e21aa41dac`.

| Key | Bytes | SHA-256 |
|---|---:|---|
| `ledger/segments/sha256/a2cd33e4440939e508faedf4572392e2120f3d4db9fb7ed73c380dce9a217f22` | 1,982,917 | `a2cd33e4440939e508faedf4572392e2120f3d4db9fb7ed73c380dce9a217f22` |
| `ledger/manifests/00000007.json` | 263 | `097080fa5643f9a5b674c66d84d8acf2313cced595f10e370720cecc0cd4f1a4` |
| `ledger/manifests/00000007.final.json` | 151 | `c00360c5301f151ff18ac3677cf90bc2b2cec39d9bc5a64ef6763ddcc6794861` |
| `ledger/segments/sha256/7aa1aec81c1dc7be312e52c03adee9310ef0dc716ecd897580677aa0297d90d6` | 4,193,834 | `7aa1aec81c1dc7be312e52c03adee9310ef0dc716ecd897580677aa0297d90d6` |
| `ledger/segments/sha256/6125e9a2018916e091c2ef5dbc4d332aa51e1331c39b4c9fdd742692bdc65ebf` | 4,120,336 | `6125e9a2018916e091c2ef5dbc4d332aa51e1331c39b4c9fdd742692bdc65ebf` |
| `ledger/manifests/00000008.json` | 369 | `b2b88fd93081f84f440e5beac7fa773532313c076abab6c21013c7e21aa41dac` |
| `ledger/manifests/00000008.final.json` | 151 | `e207b3045e70e158319748b7988d0c0505597b4b757a8f0ab89872ed8de453d4` |

| Size | Bytes |
|---|---:|
| Ledger now | 64,504,174 |
| Added | 10,298,021 |
| Ledger after | 74,802,195 |
| Cap | 167,772,160 |
| Headroom | 92,969,965 |
| Neon growth if later loaded (disposable measurement) | about 15,600,000 per branch |

The proposed event stream has SHA-256 `a4a96ecb9cffb337cf1a25c8c78cc9ae2ab37476e58fe08632361680dd1737f7`.

## What G4b would do

1. Write the append command and its tests, offline. It does not exist: the Track L command requires an empty ledger. It would be pinned to the current head and the seven digests above, and independently reviewed.
2. Re-download the ledger and confirm the head is still sequence 6.
3. Write the seven objects create-only, read them back, and rebuild from R2 alone in disposable PostgreSQL.

No outcome source is read again.

## Other decisions

1. **The 140 schedule-only games.** Their results are in the proposal; their `schedule_game` events are not, because that needs a lake identity read G4a did not list. Recommendation: append the outcomes now and authorize the identity read separately. The ledger is append-only, so nothing needs redoing.
2. **Migration 0032.** Recommendation: **do not adopt it yet.** With this data 0031's `result` and `grade` views return one row per record with no conflicts, so loading needs no schema change. What 0031 lacks is a single current result per game and an outcome coverage view. It also has two latent defects that would appear only once a conflict or correction exists: it lists conflicting records as if each were current, and applies a correction to every record sharing a key. Decide when something will query outcomes. The draft stays in `contracts/drafts/`.
3. **Private scratch files.** `~/cks-private/step15-g4a-2026-12-24/` (about 360 MB, mode 700) holds scores and grades from all three passes. Recommendation: keep `passA` until the append is verified, then delete the directory.

## Reconstruction backlog (planning only)

140 games of 2025 have a result and no forecast. No forecast was generated and no further source was read. The game IDs are the entries with `inventory_forecast: false` in the pinned list `conf/history/g4a_population_v1.json`.

| Group | Games | Evidence a point-in-time reconstruction would need |
|---|---:|---|
| FBS-vs-FBS postseason | 46 | `schedule_game` identity (kickoff, neutral site, season type); a cutoff taken from each kickoff, not the week number (postseason games carry week 1); both teams' rating and measurement inputs from data captured before that cutoff; a named model bundle whose training ends before the target; proof of input capture times |
| FBS-vs-FCS regular | 94 | All of the above, plus a method that covers an FCS opponent. Whether V5 has one, and what FCS point-in-time features exist, is not verified |

Open for both: whether any input was captured before kickoff or only retrospectively. If only retrospectively, the result is `RECONSTRUCTED` and can never be labelled an original forecast. Market lines are needed only to grade, not to forecast; their availability for these games is not verified.
