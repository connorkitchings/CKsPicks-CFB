# Roadmap realignment, documentation reconciliation and Step 1.5 planning

- **Status:** Implemented (2026-12-25). Documentation only.
- **Approval:** Owner approved the plan and eight refinements on 2026-12-25, including the local commit and integration into local `dev`.

## Goal and acceptance

Record the accepted strategic direction, turn the paused migration `0032` draft into a decision-complete offline contract kept Draft, and produce two next-session prompts. Accepted when strict MkDocs and `git diff --check` pass, only documentation paths change and one commit reaches local `dev`.

## Decisions

1. Three parallel workstreams (data and operations; model research; website and historical product) replace strictly sequential ordering. Phase and step IDs are kept.
2. Step 1.5 has a bounded definition of done; excluded work moves with prerequisites.
3. Steps 1.7 and 1.8 merge; no automated pruning.
4. Migration `0032`: canonical migration history, new query-object names, automatic application only in a verified disposable bootstrap.
5. A corrected result makes that game's grades ineligible for aggregates; a later grade correction does not restore them.
6. Selecting a grading version does not give one grade per game-target; aggregates need an explicit release or run and benchmark selection and fail closed.
7. V6: methodology and an outcome-blind audit come before any decision about sealed recovery; approvals come before any recovery that opens protected inputs.
8. The blend stays conditionally eligible under the current rules; stack and B are not adoptable. V5 stays operational.
9. Repository synchronization uses a verified bundle and one preservation reference; no merge exception is pre-authorized.

## Constraints

No code, migration, test, live read, download, fetch, push, backup, cleanup, deletion, protocol change or publication.

## Changes

[Roadmap](../../planning/project-roadmap.md), [Draft 0032 contract](step15-migration-0032.md), [Step 1.5 amendment A12](../2026-12-23/step15-game-history-ledger.md), supersession notices and index and guidance updates.

## Validation

`uv run mkdocs build --strict`, `git diff --check`, a search for the superseded ordering in current documents and a path check.

## Handoff

Next: the repository synchronization checkpoint (roadmap section 8), then implementation approval of the `0032` contract. V6 methodology planning may run in parallel.
