# 2026-12-18 03: Phase E corrective engineering and rehearsal

Branch `connorkitchings/phase-e-rehearsal` (off `dev` `baec4376`). No push, no 2026 read, no ledger look, no declaration.

## Done
- **Library** (`eb40dc36`): P9 fixed {B, D} Holm family with the dropped rule as a reported sensitivity; `scoring_convergence`; public PMF builders; `scale_control_status`; `fit_key_weights`, `fit_scale_model` and `MarginPmf.mean` moved from `@` to `einsum`, which removes the spurious matmul flags (einsum matches a pure-Python log-sum-exp loop to 7e-15). Null FWER, fixed vs dropped (200k draws): fixed is at or below dropped in every one of nine rho cells (for example 0.0151 vs 0.0180 at rho_in 0.9, rho_btw 0), both under 0.05. Fixed-seed simulation regression moved to the fixed-rule values.
- **Runner** (`bdea3162`): `Environment`, SPA/MCS on CRPS and win log loss (reported only), F5 reporting, scoring-time convergence, integrity propagation, `V5 stands` disposition, `runtime.json` separation, contract P9.
- **Rehearsal** (`6480686c`): ten cases at full scale all realized as intended; two runs byte-identical; about 17.5 minutes per run.
- Canonical receipts re-run on `6480686c`; both preflights byte-identical; ledger still 11 looks.

## Reported only (protected files)
- `scoring.py:281` (`recenter_pmf`) and `phase_d_selection.py:957` still emit spurious matmul RuntimeWarnings. Values are finite and gated.

## Remaining methodology decisions
- Case 3 (B advancing) is marginal at full scale; no change to thresholds.
- Historical V5 stand-in unpinned; `v5-common` unavailable (non-blocking).

## Readiness
Mechanically ready for look 12 pending owner authorization to declare. Real-outcome behaviour remains unobserved.
