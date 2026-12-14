# EPA Increment 5: 2021 pilot

- **Branch:** `connorkitchings/epa-increment5-pilot` (from `dev` at `cee2ece8`)
- **Contract:** `docs/plans/2026-12-08/cfbfastr-epa-pilot.md`, Increment 5 and Amendment 6

## Work

1. Added `sequence_epa_trace`, `score_v2_plays` and `companion_from_scored`, plus `scripts/research/cfbfastr_epa_pilot.py` and `tests/test_cfbfastr_epa_pilot.py`.
2. Ran the three stages in order; all passed. Reports copied to `docs/plans/2026-12-08/cfbfastr-epa-evidence/pilot/` and SHA-verified against receipts.
3. Recorded Amendment 6 and the results in the contract.

## Notes

- Week 5 first crashed on nullable integer columns in `labels()`; fixed (with a test) and amended into the implementation commit, so fixtures was rerun under the new code SHA. The old fixtures receipt is orphaned in the lab root.
- v2 `field_position_bin` is `unknown` for every eligible play: field-position tables are empty of signal.
- Next: the owner's decision gate.
