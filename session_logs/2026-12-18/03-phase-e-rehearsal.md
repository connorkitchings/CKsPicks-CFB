# 2026-12-18 03: Phase E corrective engineering and non-scoring rehearsal

Terra implementation session. Contract: [Phase E](../../docs/plans/2026-12-18/phase-e-predictive-distributions.md) (stays **In Progress**; amendment P9 added this session). Prior log: `02-phase-e-preflight.md`. Branch `connorkitchings/phase-e-rehearsal` (off `dev` `baec4376`), merged fast-forward into local `dev`. No push, no 2026 read, no declaration, no scoring, **look 12 unspent**.

## Outcome
Phase E is mechanically complete up to the look 12 authorization boundary. Everything below that boundary (declare, score, report, export) has run end to end, but only on **synthetic outcomes**. Synthetic rehearsal results prove the machinery and the decision branches; they are not research evidence about any model.

## Decisions
- **P9 (owner, 2026-12-18):** the Holm family is fixed at {B, D} regardless of V5 eligibility; eligibility is a separate conjunct; the earlier dropped-family rule is reported as a sensitivity only. A tightening that loosens nothing.
- **Finalist pool (owner clarification):** A enters on its own V5 gates; B and D enter only when eligibility and incremental requirements pass; if B fails and D passes the pool is {A, D} when A qualifies, else {D}; ranked by registered gain, tie order A, B, D, E, capped at two.
- **Scale wording:** `cv = 0` means the permuted scale is identical; `0 < cv < 0.03` is a non-discriminating control (not an identical forecast). `tau` and rules unchanged.
- **Runtime** is written only to `runtime.json`, outside the scientific receipts.
- **Integrity propagation:** each claim declares dependent arms (B: A, B_perm; D: A_unitbin, B_unitbin, D_plc; V5 comparison: V5 and the arm); a shared failure (V5, outcomes) blocks every disposition; evidence and the registered look are kept, no retry or substitution.
- **No-finalist export** writes a `disposition` stage ("V5 stands", child file `handoff.json`) with the parent, power, exposure and `parent_adoption_status` fields.
- **Isolation:** `Environment` has no implicit default inside the rehearsal; a guard refuses any store equal to or under the canonical lab, the real config path or the canonical ledger.
- Frozen thresholds, gates and forecasts are unchanged.

## Commits (local `dev`)
| Commit | Content |
|---|---|
| `eb40dc36` | library: P9, `scoring_convergence`, builders, `scale_control_status`, einsum fits |
| `bdea3162` | runner: `Environment`, SPA/MCS, F5 reporting, convergence, integrity propagation, disposition, contract P9 |
| `6480686c` | `phase_e_rehearsal.py` and tests; `Environment` also carries `input_pins` and `protocol_id`; construction failure becomes an arm `integrity_failure` |
| `cc78c644` | contract receipts, rehearsal section, first version of this log |
| (end-session commit) | contract status, plan index, this log |

`7098c49b` (a documentation commit about expected scores vs win probabilities, with log `04-v6-forecast-documentation.md`) was made by another session on `dev` during validation; it is not part of this work.

## Files changed
- `src/cks_picks_cfb/ratings_lab/predictive_distributions.py`, `tests/ratings_lab/test_predictive_distributions.py`
- `scripts/research/phase_e_distributions.py`, `tests/ratings_lab/test_phase_e_distributions.py`
- NEW `scripts/research/phase_e_rehearsal.py`, NEW `tests/ratings_lab/test_phase_e_rehearsal.py`
- `docs/plans/2026-12-18/phase-e-predictive-distributions.md`, `docs/plans/index.md`, this log
- Protected and unchanged (diff vs `baec4376` empty): `expected_score_selection.py`, `f3_possession.py`, `forecast_parent.py`, `scoring.py`, `phase_d_selection.py`, `multiple_comparisons.py`.

## Numerical findings
- The spurious `invalid value encountered in matmul` flags (this platform's NumPy `@` with exact-zero operands) are resolved in `predictive_distributions.py` by `einsum` in `fit_key_weights`, `fit_scale_model` and `MarginPmf.mean`. Max |einsum − pure-Python log-sum-exp loop| is 7.1e-15 (representative) and 8.9e-16 (extreme: sigma 5–40, |mu| to 60, labels ±80); all finite. Recorded in a test.
- Remaining, reported only (protected files): `scoring.py:281` (`recenter_pmf`) and `phase_d_selection.py:957` (`f3.design(...) @ fold.beta`, unconfirmed). Values are finite and PMF-gated.
- Null FWER, fixed vs dropped (200k draws; fixed ≤ dropped in all nine cells, both < 0.05): rho_in 0.3: 0.0015/0.0019, 0.0013/0.0014, 0.0019/0.0019; rho_in 0.6: 0.0051/0.0061, 0.0052/0.0054, 0.0051/0.0051; rho_in 0.9: 0.0151/0.0180, 0.0154/0.0164, 0.0145/0.0146 (rho_btw 0, 0.3, 0.6). Fixed-seed simulation regression moved to the fixed-rule values (old numbers equal the new `*_dropped` columns).
- Scoring-time convergence uses `CONVERGENCE_TOL` (1e-8); ±70 and ±100 margins and observations beyond the support tested.

## Receipts (canonical lab, clean commit `6480686c`)
Stages `ratings-lab/v1/runs/phase-e-<name>-6480686c6b38/` under `$CFB_LAB_LOCAL_ROOT/output/`. The only new canonical stages are these six; both preflights were byte-identical.

| Stage | Receipt SHA-256 |
|---|---|
| `verify-parent` | `5986bcca9a6811f240a382f4ac8de9b7cdc6cb1bc0dc808f6b8c70eeb935dc1d` |
| `verify-history` | `e27cbda459967c03b0d0be2395d75c5e3181fe9e83b577d2a77fea00295d55b1` |
| `freeze-comparators` | `ad5cccc985e7e7e3cdd0b4916322736131d53956136bd3d63aee5f3ad0fffb1b` |
| `convention-offset` | `0c18b5c8cd4ba0bb434bc472767101e4d9d9d491bbfee65f24feb207de19da04` |
| `power` | `612cbefe265ebb0a065de3bfcdb96ba92e7a82d5f1874cf93c5008856d80f945` |
| `preflight` | `readiness_gate.json` `93025118bb557cf1436f549cdc4393996ce6b28cdc8ea5af65cc2d5481593174`; `ready: true`, no failures |

Earlier receipts at `6194e622` remain in the lab but are superseded for readiness. Because stage names embed the commit, the readiness receipts must be re-run if any module in the import graph changes before declaration.

## Rehearsal (synthetic outcomes, scratchpad stores, not canonical)
`CFB_LAB_LOCAL_ROOT=<lab> PYTHONPATH=src:. uv run python scripts/research/phase_e_rehearsal.py --store <dir> --scale full|small`. Full scale (2,998 FBS + 485 FCS rows) is CLI-only; pytest runs the small scale. All ten cases realized their intended branch at both scales: no finalist ("V5 stands"); A only; B advances; D advances while B fails; two finalists (D, B); non-discriminating scale; 9 of 9 injected integrity failures propagated per the dependency map; duplicate `score` refused; `report` reproduced every output hash and registered no look; finalist and disposition exports validate. Two full runs (about 17.5 minutes each) had byte-identical receipts and summary; times are only in `runtime.json`. Stores were under the scratchpad (`.../scratchpad/fullA`, `fullB`) and are disposable. Caveats: the rehearsal lab copies `verify-history`, `freeze-comparators` and `power` from the official stages (stamped `rehearsal_copy_of`); case 3 is marginal at full scale (Holm-adjusted p about 0.034, stable under the seed).

## Validation
- `make check` on the main `dev` checkout at `7098c49b`: **passed** (ruff, contracts, 4,263 passed and 19 skipped in pytest, web lint and tests).
- An earlier `make check` run failed one test, `test_case_receipts_are_byte_identical_between_runs_and_hold_no_wall_clock`, because the other session committed `7098c49b` during the run and the receipt records the live commit; the test passes alone, with its whole file and on the clean re-run. It is sensitive to `HEAD` moving mid-run by design.
- `git diff --check` clean; `uv run mkdocs build --strict` exit 0 (INFO notices about archived links only).
- Canonical ledger: 11 looks. `conf/research/offseason_2027/phase_e_distributions.json`: absent. No rehearsal stage under the canonical `runs/`.

## Outstanding limitations
- Declaration, scoring (look 12), report, export and disposition are not done; behavior on real outcomes is unobserved.
- Historical V5 stand-in unpinned; `v5-common` unavailable (non-blocking).
- Matmul warnings remain in two protected files (reported only).
- `verify-history` takes about 6 minutes cold.
- The rehearsal harness is not a substitute for the real preflight at the declaration commit.

## Next steps
1. Owner decides whether to authorize declaration and look 12.
2. If yes: confirm clean `dev`, re-run the six non-scoring commands plus two preflights if any module changed, then `declare --authorized`, `score`, `report`, `export`.
3. Record the outcome in the contract and `docs/status.md`; Phase F (2026 holdout) needs its own authorization.

## Resume prompt (copy-ready)
```
Resume Phase E of ckspicks-cfb at the look 12 authorization boundary. Read AGENTS.md, docs/status.md, docs/plans/2026-12-18/phase-e-predictive-distributions.md (status In Progress, amendments P1-P9) and session_logs/2026-12-18/03-phase-e-rehearsal.md. State on local dev: corrective engineering (P9 fixed {B,D} Holm family, scoring-time convergence, einsum fits), Environment injection, SPA/MCS, F5 reporting, integrity propagation, "V5 stands" disposition and a ten-case synthetic-outcome rehearsal are all done and validated; receipts exist at clean commit 6480686c. The ledger has 11 looks, conf/research/offseason_2027/phase_e_distributions.json does not exist, and look 12 is unspent. Rehearsal results are synthetic, not evidence. Do not declare, score, push or touch 2026 data until I explicitly authorize it. First: verify dev is clean, ledger has 11 looks, the declaration config is absent, and whether the import graph changed since 6480686c (if so, the readiness receipts and two byte-identical preflights must be re-run). Then ask me whether to authorize `declare --authorized` and look 12.
```
