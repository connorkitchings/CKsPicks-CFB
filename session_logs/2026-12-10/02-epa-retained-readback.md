# Session: Retained-PPA readback harness (Increment 10 step 4(b))

## TL;DR

- **Worked On:** a by-ID readback of a retained season release, for the EPA rollback evidence.
- **Outcome:** `web/scripts/release-readback.ts` reads any release by exact ID and compares the reads taken before and after the EPA activation. Local only.
- **Plan Contract:** [`docs/plans/2026-12-09/cfbfastr-epa-adoption.md`](../../docs/plans/2026-12-09/cfbfastr-epa-adoption.md)
- **Approval / Status:** owner-approved plan; Increments 9 and 10 stay open.
- **Blockers:** none. The live run waits for the verified final close.
- **Next:** after the close, run the invocation in Increment 10 step 4 against Preview.

**tags:** ["epa", "web", "release", "testing"]

## Context and Decisions

- The website resolves only the active release, so a superseded release needed its own by-ID path.
- The harness reuses the reader's chart-set resolution, release scoping and label selection, so a fallback to the active release would show up.
- It supplies data and label evidence only. The browser check in step 4(a) is still required.

## Work Completed

- `loadReleaseById` in the reader; the active-release path behaves as before.
- Readback, validation and comparison module, plus the `read` / `compare` CLI. Each query runs in a read-only transaction.
- Disposable-Postgres tests: a PPA release reads back unchanged after an EPA release is activated; unknown and wrong-environment IDs are refused before any sample query.
- `compare` also requires a non-null `epa_per_possession` value in `team_possession_stats` and equal non-null counts, per column and per metric, between the two reads.
- A week-3 test release holds values in all four PPA tables and is sealed before staging. It passes the final-close expectation with only the week changed; the same release without `epa_per_possession` fails it.

## Files Modified

- `web/src/lib/season-release-context.ts` — `loadReleaseById`.
- `web/src/lib/release-readback.ts`, `web/scripts/release-readback.ts` — new, with tests.
- `web/package.json` — `test:publication` also runs `scripts/**/*.test.ts`.
- `tests/test_season_release_postgres.py` — replay bridge generalized; four readback tests.
- `tests/season_candidates_week3.py`, `tests/test_season_candidates_week3.py` — new week-3 candidates, plus a hash pin on the unchanged week-2 fixture.
- `tests/season_candidates.py` — `seal` accepts an `identity`.
- `docs/plans/2026-12-09/cfbfastr-epa-adoption.md` — invocation and what `compare` requires.

## Validation

Run on commit `17d39a68` (only this log changed afterwards):

- [x] `uv run pytest tests/test_season_candidates_week3.py tests/test_season_release_postgres.py -rs`: 154 passed, 0 skipped.
- [x] `uv run pytest tests/test_season_verification.py`: 84 passed.
- [x] `npm --prefix web run test:publication`: 574 passed, 1 skipped.
- [x] The negative readback test fails its assertion when built with `epa_per_possession` (the comparison passes instead).
- [x] `make check`: 3334 Python tests passed, 17 skipped; web unit tests 574 passed, 1 skipped; lint, typecheck and build passed.
- [x] `make web-e2e`: 558 passed, 10 skipped.
- [x] `uv run mkdocs build --strict` and `git diff --check`.
- [x] `staging_set` is `resume_v1` in both projection-set files.

## Amendments and Blockers

- Each evidence table also records `non_null` counts per PPA or EPA column, because five sample rows cannot show that a column is null everywhere.
- `charts_v1` releases are refused; samples are defined for `charts_v2` and `charts_v3` only.
- The Neon HTTP path is tested only with a stubbed `fetch`; it has not contacted a Neon database.

## Handoff Notes

- **Resume at:** post-close Preview rehearsal.
- **Watch out for:** `pre.json` must be taken while the final-close release is still active. `staging_set` stays `resume_v1` until the close is verified.
