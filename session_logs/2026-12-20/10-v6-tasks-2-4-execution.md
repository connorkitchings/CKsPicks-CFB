# V6 Tasks 2–4 execution (orchestrator, Terra implementation session)

Contract: [V6 completion contract](../../docs/plans/2026-12-20/v6-completion-contract.md) (approved 2026-12-20). Worker logs: `07` scorecard, `08` claim control, `09` holdout inventory. No amendments to the contract text.

## Outcome
- Step 0 (`145e2055`): the look 13 rehearsal test no longer asserts the canonical config is absent; it compares the config against a snapshot taken before the rehearsal.
- Task 2: historical scorecard run from the clean declaration commit, second run byte-identical, receipt `ratings-lab/v1/readouts/historical-scorecard-06a10df17eae/`, readout register entry, overwrite refused. Results: [v6-historical-scorecard](../../docs/plans/2026-12-20/v6-historical-scorecard.md).
- Task 3: **FAIL** on the V4 spread criterion (about 0.37 blend, 0.44 stack against 0.02); V2 inconclusive (denominators under 100). Amendment 21 is not operative and the protocol and `protocol.yaml` are unchanged. Receipt `ratings-lab/v1/runs/claim-control-validation-ffc731a4c0db/receipt.json`.
- Task 4: inventory complete and reproducible (two runs, identical hashes) at `~/cfb_ratings_lab_v6/output/holdout-2026/`; **confirmation blocked** (Weeks 0–6 all inputs, Week 7 named inputs, Week 14 exceptions file).

## Decisions
- Owner decision this session: the V5 team-score anchor is gated on the registered Phase D value (9.58545); the contract's 9.586 is a double rounding. Contract text not edited.
- Worker judgement calls on Task 3 (candidates, "clears", spread as range) are listed in the contract Results section for owner review.
- Scorecard test file renamed to `tests/research/test_historical_scorecard_readout.py` (basename collision).

## Files changed
Scorecard script, declaration JSON, tests, results doc; `claim_control.py`, validation script, tests, contract Results section; holdout exporter, tests, readiness-plan entry; contract status table and checklist; `docs/plans/index.md`; session logs 07–10. `docs/status.md` unchanged (no week or run change).

## Validation
`make check` passed, `git diff --check` clean, `uv run mkdocs build --strict` built (existing anchor INFO notices only). Focused tests: scorecard 34, claim control 16, holdout 17. Ledger held 13 looks throughout; no 2026 forecast, residual or label was created. Not pushed.

## Blockers and next step
1. Owner decides D7 and whether to authorize remediation of the Weeks 0–6, Week 7 and Week 14 timing gaps.
2. Owner decides whether the 0.02 spread limit and the spread definition warrant a new validation authorization (the amendment 16 rules govern until then).
3. Task 5 needs a separate authorization. Tasks 6 and 7 stay unauthorized.
