# Session: Phase E look 12 — declare, score, report, export

## TL;DR

- **Worked On:** Corrected one safeguard test, declared the Phase E configuration, spent ledger look 12, reproduced the report, exported the finalists, and recorded the results.
- **Outcome:** Finalist **B** (variable-scale Gaussian). A fails the calibration-slope gate (1.158); D fails its incremental rules (Holm-adjusted p 0.075); E deferred. `parent_adoption_status: blocked_by_amendment_16`: no operational adoption, no holdout eligibility. V5 remains operational.
- **Plan Contract:** [`docs/plans/2026-12-18/phase-e-predictive-distributions.md`](../../docs/plans/2026-12-18/phase-e-predictive-distributions.md)
- **Approval / Status:** Owner authorized the full run on 2026-12-19, reusing the readiness receipts from `6480686c`. Contract status: Implemented, look 12.
- **Blockers:** None.
- **Next:** Owner decisions, in order: the Amendment 2 (E2) decision, then Phase F authorization. Both are owner-only.

**tags:** ["research", "v6", "phase-e", "ledger-look-12"]

## Context and Decisions

- The test `test_tests_use_a_temporary_lab_and_never_the_real_declaration` asserted the real config was absent, which would fail once declared. It now compares the config's bytes with a snapshot taken at import. The tests are outside the hashed import graph; module hashes matched the `6480686c` preflight exactly.
- Integrity inspection before report and export: `integrity.failed` was empty (no shared-input or arm failure), so export proceeded.
- HEAD stayed at the declaration commit `c427fa51` through score, report and export.

## Work Completed

- Test correction committed (`736824c8`); Phase E tests passed (192).
- Declared with the preflight stage `phase-e-preflight-6480686c6b38/preflight.json`; committed as `c427fa51`; `make check` passed before the look.
- Scored (look 12, run `phase-e-distributions-c427fa518666`); `report` reproduced every output hash and registered nothing (ledger stays at 12 looks); export wrote the finalists stage.
- Recorded the results in the contract's "Look 12 results" section, the plans index, the completion plan, the roadmap and the checkpoints page.

## Files Modified

- `tests/ratings_lab/test_phase_e_distributions.py` — declaration-untouched assertion.
- `conf/research/offseason_2027/phase_e_distributions.json` — the declaration.
- `docs/plans/2026-12-18/phase-e-predictive-distributions.md`, `docs/plans/index.md`, `docs/plans/2026-12-14/v6-research-completion.md`, `docs/planning/v6-roadmap.md`, `docs/planning/v6-checkpoints.md` — results and status.

## Validation

- [x] Phase E tests (distributions and rehearsal) pass
- [x] `make check` at the declaration commit
- [x] `report` reproduces all output hashes
- [x] `make check` after the docs changes
- [x] `git diff --check`

## Amendments and Blockers

- None. No threshold, runner or code change after the declaration. No 2026 data, Production, Neon or push action.

## Handoff Notes

- **Resume at:** Owner decision on Amendment 2 (E2), then Phase F authorization.
- **Watch out for:** B's gain over A (0.0103 CRPS points) is just under its observed MDE; the shuffled controls also clear the V5 gates, so those gates reflect the mean. Do not describe B as adopted.
