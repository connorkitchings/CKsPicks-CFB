# Step 1.5 stages 1a to 1c: migration 0032, identity tooling, certification requirements (offline)

**Status:** Draft (2026-12-25). Paused by the owner before implementation, pending a strategic project and roadmap review. **This document authorizes nothing.** It does not change the [Step 1.5 contract](../2026-12-23/step15-game-history-ledger.md), the [project roadmap](../../planning/project-roadmap.md) or the [next-session plan](../2026-12-24/step15-next-session-plan.md).

**Implemented from this draft:** nothing. No migration, code, tool, test, rehearsal or evidence exists for it.

**Standing block (unchanged):** no website, report, evaluation or certification may use outcome data until migration 0032 is applied and verified on the branch it reads.

## Authorization history

On 2026-12-25 the owner approved an offline session for stages 1a to 1c, then paused it during planning, before approving this plan. Implementation and cleanup need a new authorization.

Owner decisions stated with that approval, to be confirmed or revised in the review:

1. Keep recorded grades visible when their game's result sources disagree, flagged `result_conflict`.
2. Exclude conflicted grades from ordinary analytical and performance aggregates by default. Never select a winning result source or recompute a historical grade.
3. Keep result conflicts and grade conflicts distinct.

## Open issues in this draft

- **Correcting a conflicted key is impossible.** `replay.py` refuses a correction on a conflicted outcome key, and refuses further records once a key is corrected. The "correction beside a conflicting original" test in part 3 describes a state a valid ledger cannot hold, and a conflicted result or grade has no resolution path.
- **The gated migration directory is an unreviewed design choice.** It is one way to keep an ordinary `migrate_db.py` run from applying 0032.
- **No independent review** of this plan has been done.

## Proposed work

Everything below is proposed only. The baseline is local `dev` at `ce1cb8a8`: R2, Preview and Production at ledger sequence 8, 102,815 events.

### 1. Migration 0032

Location `contracts/gated/0032_history_outcomes.sql` (new directory), moved to `contracts/migrations/` only after live deployment, as a separately approved step. Start from the draft in `contracts/drafts/`, which stays in place because its tool and test use it. Each query object is a function `x_as_of(as_of)` plus a view `x`.

- `effective_events`: a correction chain applies only to the event it starts from, not to every row sharing type and key.
- Outcome records: equal content merges; differing content is conflicted with null values; a correction resolves the original it starts from and identical copies.
- Drop and recreate `result`, `grade` and `grades_for(grading_version)` with `grading_version`, `market_snapshot_id` and `market_quote_id`. `grade` carries `result_conflict`, `grade_conflict` and a result status (agreed, conflicted, absent).
- `grade_eligible` excludes both kinds of conflict and is the default for aggregates; `grade` is the audit view.
- Add `game_result` and `outcome_conflict`.
- `history.coverage_population()`: an immutable function holding the pinned lists from `conf/history/g4a_population_v1.json`, with an equality test.
- `outcome_coverage` per season, population and season type, with result status and family presence, grade status per target, forecast provenance, grades by forecast, completion basis and publication status. Held games count as held, never missing; absent records are `NOT_VERIFIED`; anything the ledger cannot derive is reported as a gap.
- `SELECT` and `EXECUTE` for `cks_pipeline` only.

### 2. Guarded apply paths

In `db/production_history.py`, `db/migrations.py` and `scripts/pipeline/migrate_db.py`:

- Explicit `--preview-history-0032` and `--production-history-0032` flags, with the existing target URL checks before connecting.
- One transaction: target owner role, lock on `schema_migrations`, checks of the recorded 0031 checksum, 0031 fingerprint, 0032 file checksum, ledger head 8 and 102,815 events, plus the active release on Production. Apply, record, verify the post-0032 fingerprint, views and grants. A rerun only verifies.
- The fingerprint checks, the Preview and Production history tools and the outcome loader accept a recorded 0032 only with the pinned checksum and matching schema state.

### 3. Verification

- Synthetic tests: event-specific corrections, in-family and cross-family conflicts, grade conflicts, eligibility exclusion, as-of at each manifest, web-role refusal, ordinary runs never applying 0032, every guard refusal, rollback leaving 0031 intact.
- Regression for `forecast`, `forecast_attestation`, `market_snapshot`, `market_at` and `coverage_matrix`, including correction cases.
- Rehearsal script: verify the retained ledger against pinned objects, load all events into disposable PostgreSQL, digest existing views, apply 0032 through the guarded code, compare, reconcile coverage with the G4a measurement, on PostgreSQL 14 and 18.7.
- Independent review, `make check`, evidence produced from the reviewed commit.

### 4. Identity tooling for 140 games

`scripts/ops/history_schedule_identity.py`, synthetic tests only: a Preview `catalog.dataset_versions` read, a digest-checked 2025 lake identity read with held keys refused, and an offline build of exactly 46 FBS-vs-FBS postseason and 94 FBS-vs-FCS regular `schedule_game` events, built twice byte-identically, with a staged manifest 9 plan. No R2 append command until the digests are reviewed. No live reads in this work.

### 5. Cleanup and closeout

Delete `step15-g3-2026-12-24`, `step15-g4b-2026-12-24` and `step15-preview-outcomes-2026-12-24` under `~/cks-private/` only after the rehearsal is verified, preserving anything unique first. **Suspended: all three are preserved.** Closeout would cover evidence, coverage certification requirements, and four approval packages (Preview 0032, Production 0032, identity reads, schedule append and projection).
