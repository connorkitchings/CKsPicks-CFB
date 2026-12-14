# EPA Increment 4: versioned play fields

- **Branch:** `connorkitchings/epa-increment4-fields` (from `dev` at `af60e84e`)
- **Contract:** `docs/plans/2026-12-08/cfbfastr-epa-pilot.md`, Increment 4 and Amendment 5

## Work

1. Recorded Amendment 5 (owner decisions of 2026-12-09) in a separate docs commit.
2. Registered `byplay_epa` / `byplay_epa_v1` in `schema_contracts.py`, `silver/contracts.py` and `play_identity.py`.
3. Added `src/cks_picks_cfb/epa/fields.py` (`validate_byplay_epa`, `build_byplay_epa`, `attach_epa_fields`) and `tests/test_epa_fields.py` (29 tests).

## Results

- Schema SHA-256: `eaedd5b23fded6bba332e7e5057d55dfd8debe8b1cf1c9520af3d42354c6e5c1`.
- Focused suites: 235 passed, 2 skipped. `make contracts-check` passes.
- No R2 or lab writes. Nothing pushed.

## Notes

- `EPA_MISSING_REASONS` lives in `schema_contracts.py` (re-exported by `epa/fields.py`) to avoid an xgboost import cycle.
- Next: Increment 5 (2021 pilot, local lab root only).
