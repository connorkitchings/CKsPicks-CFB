# Step 1.5 offline package: migration 0032, restricted-migration gate, identity and certification tooling

- **Status:** Implemented (offline, 2026-12-26). The owner approved this contract for **offline implementation only** on 2026-12-25, after the synchronization checkpoint closed at `7c176cef`. It authorizes no live operation. The [live gates](step15-live-gates.md) were approved separately and completed on 2026-12-26 with [sequence 9 certification](evidence/step15-0032/README.md#certification-at-sequence-9-step-15-closeout).
- **Implementation log:** `session_logs/2026-12-25/05-step15-0032-implementation.md`. Commit locally and integrate into local `dev`; no push.
- **Parent:** [Step 1.5 contract](../2026-12-23/step15-game-history-ledger.md) (amendment A12). Roadmap: [W1, Step 1.5](../../planning/project-roadmap.md).
- **Implemented from it:** A to D, their tests, the [rehearsal evidence](evidence/step15-0032/README.md) and the [four approval packages](step15-live-gates.md). At offline close, nothing had run against a live database or R2.
- **Standing block:** no website, report, evaluation or certification may use outcome data until `0032` is applied and verified on the branch it reads.

## History

On 2026-12-25 the owner approved an offline session for stages 1a to 1c and paused it during planning. A strategic review followed, and the owner approved the [roadmap realignment](project-roadmap-realignment.md), which asked for this contract to be made decision-complete and to stay Draft. The paused draft is in git at `3cc6bfbf`.

Owner decisions already made: recorded grades stay visible under a result conflict, flagged; conflicted grades are excluded from aggregates; no source is ever picked as a winner and no grade is recomputed; result and grade conflicts stay distinct; canonical migration history with new query-object names; conservative stale-grade exclusion.

## Goal and acceptance

Deliver, offline only, everything needed to request the live gates:

1. `0032` and its restricted-migration gate, tested on disposable PostgreSQL and rehearsed against a full ledger copy.
2. Identity tooling that can build exactly the 140 missing schedule events.
3. A reusable ledger increment description, and the certification tool.
4. Four approval packages: Preview `0032`, Production `0032`, identity reads and build, manifest 9 append and projection.

Accepted when every verification item below passes, `make check` passes once on the finished tree, an independent review finds no open must-fix item, and the packages are written.

**Not authorized:** live reads, R2 writes, remote database connections, dependency downloads, fetch, push, deletion of the private directories, held outcomes, research changes.

## Baseline

Local `dev` after the roadmap realignment commit. R2, Preview and Production at ledger sequence 8, head `b2b88fd9…1dac`, 102,815 events ([Production evidence](../2026-12-24/evidence/track-o-production/README.md)).

Facts verified in code that shape the design:

- A bootstrap loads `contracts/schema.sql` and then runs `0002..N` again. `0031` uses `CREATE OR REPLACE` on `result_as_of`, `grade_as_of`, `grades_for`, `result` and `grade`, so `0032` must not reuse those names with different columns.
- `replay.py`: every correctable non-outcome type is single-valued per key and `forecast_recorded` is not correctable, so `history.effective_events` cannot misapply a correction to them in a writer-valid ledger. It stays unchanged, as do the forecast, market, schedule and coverage objects. It is not for outcome consumers.
- `replay.py`: the chain head of an outcome key is its first original; identical copies are one record; a correction targets that head and supersedes the whole key; later records are refused; a conflicted key cannot be corrected.
- `HistoryProjector.load` does not replay, and `cks_pipeline` has direct `INSERT`.
- One game-target can hold several grade records: each retained 2026 release has its own forecast and grade per game-target, and seven grading versions exist.

## Ordered changes

### A. `contracts/migrations/0032_history_outcomes.sql`

Drops views `history.result`, `history.grade` and functions `result_as_of`, `grade_as_of`, `grades_for` (no consumers), plus its own objects, views first, all `IF EXISTS`; then plain `CREATE`. No later migration may reuse a `0031` or `0032` object name with different columns.

**Interfaces and grain.** Every function takes an optional manifest-sequence as-of. Each view is its function at `NULL`.

| Object | One row per | Uniqueness guarantee | Safe to aggregate |
|---|---|---|---|
| `outcome_record_as_of` (function only, internal) | `(event_type, logical_key)` | Guaranteed | No |
| `result_record` | `(season, game_id, source_family)` | Guaranteed | Not across families |
| `game_result` | `(season, game_id)` | Guaranteed | Yes; values are NULL unless every family record is unconflicted and all three value fields are exactly equal as source text |
| `grade_audit` | Grade key: `(season, game_id, target, forecast_id or unlinked_run_ref, grading_version, market_snapshot_id, market_quote_id)` | One per key; **several per game-target** | No |
| `grade_selection(...)` (function only) | `(season, game_id, target)` within an explicit selection | Guaranteed, or it raises | Yes; the only supported aggregate entry point |
| `outcome_conflict` | Conflicted record or cross-family disagreement or orphan correction | Guaranteed | No |

`grade_audit` carries `result_status` (`agreed`, `conflicted`, `absent`), `result_conflict`, `result_corrected`, `grade_conflict`, the three identity columns and the evidence. Values are preserved under a result conflict or correction and are NULL under a grade conflict.

**Aggregate selection.**

```
history.grade_selection(
    season TEXT, grading_versions TEXT[],
    source_family TEXT,        -- 'release' or 'legacy'
    selector_ids TEXT[],       -- release_id values, or legacy run_id values
    picks JSONB DEFAULT NULL, as_of BIGINT DEFAULT NULL)
```

- Every argument except the last two is required and non-empty; NULL or empty raises.
- A grade is selected when an evidence entry of the given family names one of the selector ids. Matching uses the evidence of **every** record under the key, originals and corrections, so a correction cannot silently drop a game from a selection; returned values are the effective ones. There is no default release, no "latest" and no preferred version.
- **Every selector id and every grading version must match at least one grade in the season**, else it raises. A selection that matches but does not cover every game is legitimate; completeness is the caller's check against a pinned denominator.
- `picks` resolves overlaps, one game-target at a time: each entry names the whole grade key `{game_id, target, forecast_id or unlinked_run_ref, grading_version, market_snapshot_id, market_quote_id}` (JSON nulls allowed). It narrows that game-target to that exact selected row. Retained releases share game-targets, so two releases can be selected together only with a pick for each overlap. A pick matching no selected row, or two picks for one game-target, raises.
- **Fail closed:** uniqueness per `(game_id, target)` is checked on the selected `grade_audit` rows **before** any eligibility exclusion, so excluding one of two candidates can never promote the other. Any remaining duplicate raises with the count and returns nothing.
- Returns only eligible rows: no result conflict, no grade conflict, result not corrected, and `result_status = 'agreed'`. Excluded rows are visible in `grade_audit`.

**Stale grades.** If any result record of a game has been corrected, every grade of that game is `result_corrected` and ineligible. A later grade correction does **not** restore eligibility: it may change provenance only, and the ledger does not say which result a grade was computed from. Recorded values stay for audit. Re-establishing consistency is out of scope and would need its own approval.

**Record semantics.**

- `contents` is the number of distinct `content_digest` values among a key's **originals**; correction replacements are not counted. More than one without a correction means conflicted, values NULL.
- A correction chain starts at the first original by ledger position, follows `supersedes` and resolves the whole key, identical copies included. The whole effective payload, including `forecast_link` (outside the key and digest), comes from the chain head.
- Uncorrected identical copies use the first original's payload with united evidence.
- Defensive, unreachable through the writer: conflicted if a correction coexists with `contents > 1`, targets repeat, a target is not the first original or a correction of the same key and type at an earlier `(manifest_seq, event_index)`, not exactly one correction targets the first, or an original follows a correction. A correction with no original appears in `outcome_conflict`.
- As-of filters originals and corrections by `manifest_seq`. Replay is a left fold, so every prefix is a valid state.

No coverage view, no ID lists in SQL, `coverage_matrix` unchanged.

**Privileges.** `REVOKE ALL` from `PUBLIC`, `cks_web` and `cks_pipeline` on every new object (functions default to `PUBLIC EXECUTE`), then `SELECT` and `EXECUTE` to `cks_pipeline` only.

**Projection guard.** A genesis replay of the ledger before the first insert, and over the full target in `local_ledger`; the projector refuses a replay-invalid ledger.

### B. Restricted-migration gate

One canonical history. `db/migrations.py` holds `RESTRICTED = {"0032": <sha256>}`. The hash is checked at runtime on every path, including `--migrations <dir>`, and by a test; the `0032` text inside the `schema.sql` beside that directory must match the same hash.

**No path through `apply_migrations`, including the Preview and Production history-only paths, runs a restricted version** outside a verified disposable bootstrap or the explicit apply core below. A future `0033` rollback is restricted too, with its own fingerprint.

**An empty-looking database is not proof that a target is safe.** Restricted migrations run automatically only inside a verified disposable bootstrap, which needs all of:

1. The caller passes an explicit bootstrap context holding a random token (a code argument; no environment variable or `.env` value can supply it).
2. The connection target is a Unix socket or loopback host, with no `hostaddr` override and none of `PGHOST`, `PGHOSTADDR`, `PGPORT`, `PGDATABASE`, `PGSERVICE`, `PGSERVICEFILE` or `PGOPTIONS` set.
3. The database itself carries the same token in its database comment, written by whoever created the disposable database. A client connection option cannot set it.
4. The database is empty: no `public.games`, no `schema_migrations` rows, no `history` schema. A partial state (any of these without the others) refuses.

Behavior:

| Target | Ordinary run |
|---|---|
| Verified disposable bootstrap | Applies `schema.sql`, then all migrations |
| Empty but unverified | **Refuses before any write**, because `schema.sql` carries the restricted SQL |
| Non-empty, `0032` not recorded | Applies and **commits** earlier unrestricted migrations, stops before `0032`, applies nothing after it and returns it as held (callers updated for applied and held lists); the CLI exits non-zero if an unrestricted migration sits behind it |
| `0032` recorded | Checks the checksum and continues |

The context is created by one disposable-database helper used by `season/archive/pg_disposable.py` (restore and recovery) and the test harness. The helper **stamps only a database it created itself**: given a server URL such as CI's `TEST_DATABASE_URL`, it creates a new uniquely named database, comments it and returns its URL; it never stamps an existing one. Tests that reset by dropping `ops`, `catalog` and `public` (`test_migration_integration`, `test_matchup_6a_bridge`, `test_publish_matchup_data`, `test_promotion`) switch to it, and any reset also drops `history`. Every existing `apply_migrations` bootstrap caller is updated. `schema.sql` carries `0032` verbatim after `0031`.

**Local databases that are not disposable** have two explicit commands, both limited to a loopback or socket host: `--bootstrap-local NAME` (creates a new database through the helper, then bootstraps it) and `--restricted 0032 --target local` (upgrades a database already at `0031`, with no ledger pins).

**Accepted limitation:** a new or rebuilt Neon database cannot be bootstrapped by the ordinary command. It needs a reviewed change that pins the new target. `contracts/README.md` documents this at implementation.

**Explicit apply** on a real target: `migrate_db.py --restricted 0032 --target {preview,production}` (plus `local`, above; plus `--expected-active-release` for Production), reusing `check_preview_url` and `check_production_url`. A URL-checking wrapper around a connection-level core, with roles and expected ledger values passed in, so the disposable rehearsal calls the same core. One transaction: role check; the projector's advisory lock with `lock_timeout`; lock `schema_migrations`; installed checksums; `0031` fingerprint; ledger head and event count from the reviewed approval (today 8, `b2b88fd9…`, 102,815); apply; record; verify the post-state. Ledger values are checked only when applying. A rerun verifies the schema only, so it still passes after manifest 9.

**State helper.** The recorded versions select the pinned fingerprint (`0031` or `0032`) after the checksum check; every guard and tool uses it. The full check (ownership, grants, view definitions, fingerprint) runs on both targets with owner and pipeline roles as parameters (Preview history is owned by `cks_preview_migrator`). Touch points: `db/production_history.py` (including `apply_production_history`, which expects every file installed), the Preview `0031` path in `db/migrations.py` (a held version is neither expected nor extra when its checksum matches), `history_preview.state`, `history_production.migration_problems`, `history_preview_outcomes.check_schema`, and `history_outcomes_load.py` (hardcoded `[("0031",)]` and its receipt key).

**Rollback:** the transaction before commit; after commit a forward `0033` (views and functions only, no data change, no web access).

Retire `contracts/drafts/0032_history_outcomes.sql` and the draft-view step of `history_outcomes_dry_run.py`.

### C. Identity tooling and ledger increments

- The IDs are the `inventory_forecast: false` entries of `conf/history/g4a_population_v1.json` (46 FBS-vs-FBS postseason, 94 FBS-vs-FCS regular).
- Reuse `lake_population` and `schedule_events`, but pin the 2025 `version_id` values from committed evidence and filter references **before any read** (`lake_population` opens every validated reference, so otherwise no 2026 object could be guaranteed unread).
- Require exactly 140 keys, no missing season type, zero population conflicts; refuse held keys; season type and population must match the pinned list; two byte-identical builds.
- Target state: 102,955 events, 1,717 schedule events, manifest 9, no other event types.
- **Increment spec:** a committed, reviewed JSON file (base head, object digests, counts, totals, allowed event types) replaces the hardcoded `APPROVED` and `Expected` constants for new increments. Reuse `append_approved` and the loader; `outcomes/plan.py`, `history_outcomes_load.py`, `append.py` and `verify_against_ledger` take head, types and expected counts from the spec. **The reusable interface has no permanent sequence-8 or sequence-9 limit:** `verify_against_ledger` accepts the state before or after the increment it is given, by ledger head. Completed increments keep their own historical constants.
- No append command runs until the built digests are reviewed and approved.

### D. Certification tool

`season/history/certification.py` plus a CLI: canonical JSON from a verified replay at a pinned head and pinned denominator files, byte-identical twice.

- **Equality across three sources:** the same report is produced from an R2-only reconstruction, from Preview and from Production, and the shared sections must be byte-identical. Projection counts are computed by SQL over each database and reconciled with the replay; any difference fails.
- **Populations kept apart:** 934 (2025), 329 (2026 Weeks 0 to 6), 446 held, 445 Phase F (reference note only, not read), 8 CFP unverified; no 2026 FBS-vs-FCS denominator.
- **Axes:** schedule, forecast, market, result, grade, publication, reproducibility, prospective. Units: games, game-targets, forecast versions, records. FBS-vs-FBS and FBS-vs-FCS, regular and postseason separate.
- Statuses come only from ledger evidence; anything not derivable is `NOT_VERIFIED`. Held games are never missing. Conflicts and corrections are counted, never resolved. No accuracy, ATS or residual.
- `identity_unmatched` is reported `NOT_VERIFIED`. Measuring it later is an identity-only read restricted to pinned IDs inside SQL, under its own approval; it does not block completion.

## Validation

**Synthetic tests**, in two labelled groups.

- *Writer-valid:* single record; identical copies with different evidence, then a correction; correction chain; correction in the same manifest as its original; `forecast_link` change; in-family and cross-family conflict; grade conflict; absent result; every as-of prefix.
- *Defensive* (direct inserts of malformed states): each condition listed under record semantics.
- *Aggregation regressions:* duplicate retained release versions of one game-target (selecting two releases raises, one succeeds); multiple benchmarks (raises without `picks`, succeeds with them; unmatched or repeated pick raises); two overlapping releases each holding unique games (succeeds with one pick per overlap); an unmatched selector id or grading version raises; a selector named only by a corrected original still selects the key; multiple grading versions for one forecast (two versions raise, one succeeds); a duplicate where one candidate is ineligible still raises.
- *Stale grades:* a corrected result excludes every grade of the game, and a later provenance-only grade correction does not restore it.

**Gate and guard tests:** web-role refusal; ordinary run holds `0032` and commits the earlier migrations; `--preview-history-only` with `0032` on disk does not run it; a partial database refuses; the two local commands; ordinary run refuses an empty unverified target; each of the four bootstrap conditions missing alone refuses; verified bootstrap, then a second run; identical fingerprint from bootstrap, double bootstrap and upgrade; exact grants after `0031` re-executes; every guard refusal; rollback leaves `0031` intact; rerun; full check under Preview-style ownership; projector refuses a replay-invalid ledger.

**Existing tests to update:** the three fixtures that delete only the `0031` row (production, preview outcomes, projection); the fake-`0032` refusal test; the `result_as_of` alteration in `test_season_history_production.py`; projection queries of dropped views and its lone `0031` rerun; the outcome dry-run draft-view tests; the snapshot-tail test. One helper builds a `0031`-only database (drop `history`, delete both rows, run and record `0031`).

**Regression:** digests of `forecast`, `forecast_attestation`, `market_snapshot`, `market_at` and `coverage_matrix` identical before and after `0032`.

**Rehearsal:** read one preserved private ledger copy read-only, verify it against pinned objects, load it into disposable PostgreSQL rewound to `0031`, apply through the guarded core. Print counts only (expected 2,386 result records, 8,862 audit grades, grading columns non-null).

**CI (future zero-skip requirement):** move the history PostgreSQL suites into the database job and add them to its required modules, so a skip fails CI: `test_season_history_projection`, `_production`, `_preview_outcomes`, `_outcome_dry_run`, `_outcome_append`, `_outcome_reads` (the database-backed ones today) and the new `0032` suites. CI runs PostgreSQL 16 after the synchronization push; this work runs on the local PostgreSQL 14. The live server version is confirmed at Preview before Production. A local PostgreSQL 18.7 download is a later owner decision.

## Handoff

**Delegation:** A with its tests; B; C; D. A and B share the snapshot and fixtures and are serialized at that boundary.

**Later live gates**, each its own approval: Preview `0032`; Production `0032`; identity reads and build; manifest 9 append; Preview then Production projection; certification and closeout.

**Private directories** `step15-g3-2026-12-24`, `step15-g4b-2026-12-24` and `step15-preview-outcomes-2026-12-24` under `~/cks-private/` stay preserved pending a separate retention review and deletion approval.

**Open for the owner:** approve this contract. Decisions inside it worth checking: the `grade_selection` signature and `picks`; `result_status = 'agreed'` as an eligibility condition; refusing an empty unverified target outright; the two local commands; no ordinary bootstrap for a new Neon database.

## Review record

Two static independent reviews; no SQL was executed in either. The first covered the first decision-complete design: no blocker, must-fix items folded in. The second covered the 2026-12-25 refinements (restricted gate, `grade_selection`, stale grades): five must-fix findings (history-only path, shared-database resets, targets with no path to `0032`, overlapping releases, silently partial selections) and six minor ones, all folded in above. Those last edits were not re-reviewed; implementation ends with its own independent review. Not checked: the `scripts/ops` guard touch points against code, CI runner environment variables, and release membership in real data.

## Implementation amendments (2026-12-25/26)

Mechanical; architecture, interfaces, scope and acceptance are unchanged.

1. `outcome_record_as_of`, `grade_audit_as_of`, `outcome_conflict_as_of` and `grade_selection` carry `SET enable_nestloop = off`. On the full ledger `grade_selection` otherwise did not finish. No result, privilege or ownership changes; the setting is restored on return.
2. Each selector id and grading version must match a grade inside the combined selection, not merely somewhere in the season (stricter).
3. The stale-head race test injects the competing write between manifest loads, because the projector now reads the whole chain first.
4. `history_outcomes_load.py`: receipt key `migrations_0031_0032` became `history_version`, and `local_ledger` replays the full ledger.
5. The dry run no longer counts the dropped `result` and `grade` views.
6. The reviewed ledger pin for applying `0032` is a code constant.
7. The CI database job's timeout rose from 20 to 30 minutes.
