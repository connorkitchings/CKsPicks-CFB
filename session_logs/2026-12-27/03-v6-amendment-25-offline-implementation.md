# Session: V6 amendment 25 offline implementation

## TL;DR

- **Worked On:** Decision D, the Phase F machinery for amendment 25 and its synthetic rehearsal.
- **Outcome:** Implemented and rehearsed on synthetic data. No declaration, outcome retrieval or remote operation happened.
- **Plan Contract:** [`docs/plans/2026-12-27/v6-amendment-25-offline-implementation.md`](../../docs/plans/2026-12-27/v6-amendment-25-offline-implementation.md)
- **Approval / Status:** Decision D approved 2026-12-27. Implemented, reviewed and merged into local `dev`; not pushed. Decisions E (declaration) and F (scoring) are not authorized.
- **Blockers:** `None`
- **Next:** Owner acceptance of the closeout, then Decision E.

**tags:** ["research", "v6", "phase-f"]

## Context and Decisions

- The registered statistics are unchanged; the work is the binding, declaration, data access, one-time lifecycle, readouts and rehearsal.
- The rehearsal takes only the 445 public game ids and weeks from the committed, outcome-free served-parity gate evidence. Everything else is invented.

## Work Completed

- Amendment 25 binding and decision rules; declaration schema 2 with the code and dependency closure; explicit readers only.
- One-time scoring lifecycle and the `declare`, `score`, `verify` and `readout` command.
- Five amendment 20 descriptive tables from the stored result bundle.
- Rehearsal of the real command over the 445-game population, with one planted scenario per label.
- Final review fixes: `verify` refuses a completed run scored under a different declaration file; the alias table is now `TEAM_LOGO_MAP` (adds FIU, Hawaii, Hawai i); an offline test runs the registered protocol, evidence, outcome-source and shared-component checks against the committed files; the contract file table and README commands are corrected.

## Files Modified

- `scripts/research/phase_f_*.py` (machinery, binding, execution, cli, outcomes, teams frame, forecasts, readouts, rehearsal)
- `tests/research/test_phase_f_*.py`
- `scripts/research/README.md`, roadmap, plan index, methodology contract and implementation contract

## Validation

- [x] `uv run pytest tests/research -k phase_f` (offline scope)
- [x] `ruff check` and `ruff format --check` on `scripts/research` and `tests/research`
- [x] `mkdocs build --strict`
- [x] `git diff --check`
- [ ] `make check` (completion gate, on local `dev` after the merge)

## Amendments and Blockers

- The rehearsal keeps the small generic fixtures for the unit tests and adds the 445-game world beside them, rather than rebuilding every fixture on 445 games.
- Open risk: the one-time guard lives in the laboratory directory. A copied or restored laboratory can be scored again; binding ledger look 13 does not prevent that.
- Open: `readout` needs the scoring receipt. If a step after the stored decisions fails, the five tables cannot be produced without new code.
- Open: a rerun of `readout` at a later commit is not compared with the earlier tables.
- Synthetic data cannot show the real finals schema, retrievability, lake credentials, bucket choice or the real laboratory.

## Handoff Notes

- **Resume at:** owner decisions before Decision E.
- **Watch out for:** a change to any bound code file or package after a declaration makes `score` refuse.

## Completion gate on local `dev` (2026-12-27, offline scope)

`make check` did not pass as a single command.

- `pytest tests`: 6902 passed, 21 skipped, 16 failed. All 16 require `CFBD_API_KEY` to be set, which the offline scope removes. Their four files pass (25 tests) with a placeholder value. None is a Phase F test.
- A second full run with the placeholder stopped before any test ran: the scope guard rejects credential variables.
- Run separately and passing: ruff format and check, `contracts-check`, `quality-check`, `mkdocs build --strict`, web lint, typecheck and publication tests (586 passed, 0 failed), noon-dispatch tests (14 passed).
- Not run: `next build`, because it loads `web/.env` and `web/.env.local`. This change touches no web file.

## Validation reconciliation

No laboratory path check (owner decision). The isolated-clone `make check` passed, and the earlier gate's read of the real ratings laboratory is recorded. Details: contract section 11.

## Test isolation follow-up (2026-12-27)

Tests now need both `CKS_REAL_LAB_TESTS=1` and `CFB_LAB_LOCAL_ROOT` to reach a real laboratory. Neither earlier validation run was laboratory-isolated, and the isolated-clone run's network was open. Details: the addendum in contract section 11.
