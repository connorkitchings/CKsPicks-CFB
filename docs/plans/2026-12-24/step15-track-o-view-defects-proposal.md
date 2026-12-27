# Step 1.5 Track O: proposed resolution of the 0031 view defects

> **Superseded in part (2026-12-25):** the current scope and order are in the [project roadmap](../../planning/project-roadmap.md) (section 8), the [Draft 0032 contract](../2026-12-25/step15-migration-0032.md) and Step 1.5 amendment A12. The text below is kept as the dated record.

> **Step 1.5 closed 2026-12-26** ([certification](../2026-12-25/evidence/step15-0032/README.md#certification-at-sequence-9-step-15-closeout)).


Status (2026-12-24): **proposal only. No migration is written or applied.**

## Blocker

**No downstream consumer may use outcome data until these are fixed.** This includes the website, any report, any evaluation and Track W certification. Stored events are correct; the defects are in the query layer.

| Defect in 0031 | Effect | Current data |
|---|---|---|
| `history.effective_events` applies a correction to every row sharing type and logical key | Conflicting originals would all take one replacement | no corrections |
| `history.result` and `history.grade` list conflicting records as current | A consumer would read two values as both true | no conflicts |
| `history.grade` reads `method`, `benchmark_ref`, `result_event_id`, which grade events do not carry | Three empty columns; `history.grades_for()` returns nothing | affects all 8,862 grades |
| No per-game current result or outcome coverage view | Each consumer would invent its own | |

## Proposal

One new migration, 0032, starting from `contracts/drafts/0032_history_outcomes.sql` and completed as follows.

1. **Keep from the draft:** `outcome_record`, `result_record`, `grade_record`, `game_result_current`, `outcome_conflict`, `outcome_coverage`. A value is shown only when the records under a key agree and all source families agree.
2. **Change the draft's correction rule.** A correction resolves only the original its chain starts from. Other differing content under the same key stays `conflicted`. The draft currently lets a chain head hide them.
3. **Fix `effective_events`** to apply a chain only to the event it supersedes. Schedule, forecast, market and attestation views use it, so it needs regression tests over all of them.
4. **Replace the 0031 outcome objects.** Drop `history.result`, `history.grade`, `result_as_of`, `grade_as_of` and `grades_for`, then recreate them over the new records with `grading_version`, `market_snapshot_id` and `market_quote_id`. `grades_for` takes a grading version.
5. **Add the manifest-sequence as-of argument** to each new function, as contract section 7 requires. The draft has views only.
6. **Privileges:** `SELECT` for the pipeline role only. The web role stays without schema access until Track W.

## Verification

Synthetic conflicts, corrections of one of two conflicting originals, cross-family disagreement and as-of queries; the full ledger in disposable PostgreSQL with coverage equal to the G4a measurement; then Preview, then Production, each approved on its own.

## Questions for the owner

1. Approve drafting 0032 and its tests offline?
2. Should a grade be shown when its game's source families disagree on the score? Recommendation: show the recorded grade, marked with the game's conflict flag.
