# Step 1.5: next-session plan

> **Superseded in part (2026-12-25):** the current scope and order are in the [project roadmap](../../planning/project-roadmap.md) (section 8), the [Draft 0032 contract](../2026-12-25/step15-migration-0032.md) and Step 1.5 amendment A12. The text below is kept as the dated record.

> **Step 1.5 closed 2026-12-26** ([certification](../2026-12-25/evidence/step15-0032/README.md#certification-at-sequence-9-step-15-closeout)).


Status (2026-12-24): **proposed. Nothing here is approved.** R2, Preview and Production all hold ledger sequence 8, 102,815 events ([Production evidence](evidence/track-o-production/README.md)).

**Standing block:** no website, report, evaluation or certification may use outcome data until migration 0032 is applied and verified on the branch it reads.

## 1. Migration 0032 (first)

Source: [view-defect proposal](step15-track-o-view-defects-proposal.md).

| Stage | Work | Needs |
|---|---|---|
| 1a | Draft 0032 and tests offline: keep the draft's record and coverage views; a correction resolves only the original its chain starts from; fix `effective_events` to apply a chain only to the event it supersedes, with regression tests on every view that uses it; recreate `result`, `grade` and `grades_for` with `grading_version`, `market_snapshot_id`, `market_quote_id`; manifest-sequence as-of on each function; `SELECT` for the pipeline role only | Owner approval to draft |
| 1b | Full ledger in disposable PostgreSQL; coverage equals the G4a measurement; independent review | |
| 1c | A guarded apply path for 0032 on each branch. The 0031 schema fingerprint and the loaders require 0032 absent, so they need a pinned post-0032 fingerprint in the same reviewed change | |
| 1d | Apply and verify on Preview | Owner gate |
| 1e | Apply and verify on Production | Separate owner gate |

Open questions for the owner: approve 1a, and whether a grade is shown when its game's source families disagree (recommendation: show the recorded grade, marked with the game's conflict flag).

## 2. 140 schedule identities

Source: [identity request](step15-track-o-schedule-identity-proposal.md): 46 FBS-vs-FBS postseason and 94 FBS-vs-FCS regular games of 2025 that have results but no `schedule_game` event. Independent of 0032 and can be prepared in parallel.

| Stage | Work | Needs |
|---|---|---|
| 2a | Preview `catalog.dataset_versions` read and digest-checked 2025 lake identity read | Owner gate (identity reads) |
| 2b | Build exactly 140 events twice, byte-identical; independent review | |
| 2c | Append as manifest 9 with a command bound to the reviewed digests | Owner gate (R2 write) |
| 2d | Project to Preview, then Production | One owner gate each |

2c and 2d need new tooling: the existing append and load commands are pinned to specific objects and heads. The loader's `Expected` record and per-target entry points are the place to add a new increment.

## 3. Coverage certification (requirements)

Contract stage 9. Needs 1e and, for complete schedule context, 2d.

- **Denominators:** pinned game lists, never derived from the events being measured. 2025: 934 registered games. 2026: 775 FBS-vs-FBS regular games; CFP (8 identities) and FBS-vs-FCS stay separate and unverified.
- **Axes:** schedule, forecast, market, result and grade reported separately; FBS-vs-FBS and FBS-vs-FCS, regular and postseason separate.
- **Status per gap:** one of `not_completed`, `source_absent`, `ungraded_no_line`, `forecast_absent`, `identity_unmatched`, `held`, or `NOT_VERIFIED` where an eligible source was not read. `held` (Weeks 7 to 15, 446 games) is never counted as missing.
- **Provenance:** published, not verified and reconstructed counted separately. Conflicts counted, never resolved.
- **Reproducible:** computed as of a named manifest sequence and content hash; two runs byte-identical; equal on Preview and Production.
- **No metrics:** no accuracy, ATS or residual.
- **Measure first:** `identity_unmatched` has not been measured.

## Not in these three

2015 to 2024 outcomes, 2026 Weeks 7 to 15 (held until Phase F releases them), gap closure and any 2026 dataset (G5), the 2025 reconstruction methodology, website access (G6). See the [remaining work](step15-remaining-work.md).
