# Session: Stage-only season release for the EPA storage gate

## TL;DR

- **Worked On:** a way to stage the EPA candidate on Preview without activating it.
- **Outcome:** `run_season.py release --stage-only` (`make season-release STAGE_ONLY=1`, Preview only) commits a staged candidate and leaves the active release in place. The runbook has the Preview sequence with the storage gates between staging and activation. Local only.
- **Plan Contract:** [`docs/plans/2026-12-09/cfbfastr-epa-adoption.md`](../../docs/plans/2026-12-09/cfbfastr-epa-adoption.md)
- **Approval / Status:** owner-approved plan; Increments 9 and 10 stay open.
- **Blockers:** none. The live run waits for the verified final close.
- **Next:** after the close, run the runbook's "Preview sequence: stage, check storage, then activate".

**tags:** ["epa", "release", "ops"]

## Context and Decisions

- `release` staged and activated in one transaction, and Preview has no rollback, so a failed storage gate would have been found after activation.
- Under `--stage-only`, `stage_release` checks the expected active release (or none, for `--initial`) under the staging lock, before any write. Other callers are unchanged.
- A normal release of an already staged run reuses the candidate and activates it.

## Work Completed

- `--stage-only` flag, refused for Production before any git or database access.
- `STAGE_ONLY=1` in `make season-release`; any other nonempty value is a usage error.
- CLI tests against a disposable Postgres, including a failure after the row inserts that leaves no partial candidate.
- Runbook sequence with the size and row-footprint queries.

## Files Modified

- `src/cks_picks_cfb/season/release.py`, `scripts/pipeline/run_season.py`, `Makefile` — the flag.
- `tests/test_run_season_cli.py`, `tests/test_season_release_postgres.py` — tests.
- `docs/ops/weekly_runbook.md`, `docs/plans/2026-12-09/cfbfastr-epa-adoption.md` — sequence and mechanical amendment.

## Validation

- [x] `uv run pytest tests/test_run_season_cli.py`: 26 passed.
- [x] `uv run pytest tests/test_season_release_postgres.py -rs`: 152 passed, 0 skipped.
- [x] The footprint query and the step 1 size query, taken from the runbook, run against a disposable database with two releases: non-zero and release-scoped; an unknown ID gives 0.
- [x] `make check`, `uv run mkdocs build --strict` and `git diff --check`.
- [x] `staging_set` is `resume_v1` in both projection-set files.

## Amendments and Blockers

- Mechanical amendment: `release --stage-only`. The storage limits are unchanged.
- The footprint query has not been run on Neon; it needs XML support (`query_to_xml`).
- The runbook adds 28 MB to each branch's `pg_database_size` before applying the 70% limit, the gap to Neon's logical size measured on 2026-12-07.

## Handoff Notes

- **Resume at:** post-close Preview rehearsal.
- **Watch out for:** record the storage baseline before the first staging attempt; a staged candidate cannot be discarded. `staging_set` stays `resume_v1` until the close is verified.
