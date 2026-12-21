# V6 Phase F pre-declaration remediation

- **Status:** Approved 2026-12-21 (owner message)
- **Created:** 2026-12-21
- **Planner:** Sol
- **Approval source:** Owner message of 2026-12-21 approving the remediation and five decisions, plus five Codex requirements
- **Implementation log:** [`session_logs/2026-12-21/02-v6-pre-declaration-remediation.md`](../../../session_logs/2026-12-21/02-v6-pre-declaration-remediation.md)
- **Commit policy:** Commit on the branch `connor/v6-pre-declaration-remediation` in logical commits, merge into local `dev`, do not push

## Goal and acceptance

The outcome-blind readiness review of 2026-12-21 found the frozen state intact (13 ledger entries, unbroken hash chain, every fit and forecast hash matching) but found that the Phase F declaration did not yet fix every decision rule before outcomes:

- The 0.10 gate never binds.
- The scoring code and the outcome source are not bound to the declaration.
- Required reports are missing.
- B's MAE non-regression check (amendment 18) is missing.
- No parity check compares the reconstructed V5 with the V5 actually served.
- The real-data wiring of R0 and E2 has no anchor against registered results.
- The Task 5b session logs are missing.

**Outcome:** declaration-ready machinery and a readiness report. The real declaration is not built and nothing is scored.

Owner decisions (approved): Holm substitution for the control; stack and B reported but never adoptable; `add_plc` and `B_perm` stay excluded; literal amendment 19 precedence; the 445-game population with the existing exception, venue and manifest-stamp rulings locked.

Codex requirements: candidate-level 0.10 gate (control included); three separate result blocks; declaration binding of code, loader, protocol and source spec; served-versus-reconstructed V5 parity as a hard gate; 2025 wiring anchors for R0 and E2.

## Baseline and constraints

Branch `dev` at `f166c10d`. Work happens in worktree `.worktrees/connor-v6-pre-declaration-remediation` on `connor/v6-pre-declaration-remediation`.

**Untouched:** the forecast path (`phase_f_machinery.forecast`, `with_control_points`, `forecast_sha256`), `phase_f_inputs.py`, `phase_f_fits.py`, `phase_f_controls.py`, and the frozen-fit and forecast files.

**Must stay identical:** forecast data hashes `5f9fc3f6…` (game) and `a14b4e58…` (team); fit manifests `68867e9c…` and `c52287d1…`; ledger at 13 entries with head `44a22a3d…`.

**Never:** read a 2026 finals, grades or scores file or column for Weeks 7 to 15; write a `phase-f/` marker; build the real declaration; touch `n1a-local-release-archive`, `src/cks_picks_cfb/season/archive/`, Production or Neon writes; push.

**Stop for an owner decision:** any change to a registered threshold or the population, or any gate whose registered definition cannot be found.

The protocol is not edited: there is no new amendment, because every change implements registered text.

## Ordered changes

1. **T1, decision logic and declaration** (`scripts/research/phase_f_machinery.py`, `tests/research/test_phase_f_machinery.py`, `scripts/research/phase_f_rehearsal.py`): candidate-level 0.10 gate on both targets (control included, disclosed); result blocks `scientific_confirmation`, `adoption_eligibility`, `operational_status`; B gate gains amendment 18 MAE non-regression via `phase_e_distributions.mae_gates` semantics; sensitivity reports (game-level and team-clustered intervals, SPA and MCS, 9-block bootstrap disclosure); declaration binds module, loader, protocol and source-spec hashes plus a `decision_rules` block; `check_declaration` re-hashes everything and `score()` verifies before the started marker; adversarial synthetic tests.
2. **T2, outcome loader, synthetic only** (`scripts/research/phase_f_outcomes.py`, `tests/research/test_phase_f_outcomes.py`): `OutcomeSource`, `load_outcomes(spec, source, reader)` projecting four columns for exactly the 445 declared games, key-only preflight before the started marker, exceptions file not read.
3. **T3, V5 parity hard gate** (`scripts/research/phase_f_v5_parity.py`, tests, evidence `docs/plans/2026-12-21/evidence/v5-served-parity-2026-12-21.json`): per-week comparison of reconstructed and served V5 means and sigma at 1e-9, prediction columns only, evidence tiers A and B, unresolved weeks fail the gate.
4. **T4, 2025 wiring anchors** (`scripts/research/phase_f_wiring_anchors.py`, tests): R0 against registered look 10 values, E2 inputs against registered look 13 values, both zero gap; 2026 outcome-free sanity checks.
5. **T5, documentation:** Task 5b session logs written after the fact, an implementation log, results in this contract, pointers in `v6-task5b-forecasts.md` and `v6-path-to-confirmation.md`, declaration command updated (not run).

## Validation

- `uv run pytest tests/research/test_phase_f_machinery.py tests/research/test_phase_f_outcomes.py tests/research/test_phase_f_v5_parity.py tests/research/test_phase_f_wiring_anchors.py tests/research/test_phase_f_controls.py tests/test_export_2026_holdout.py -q`
- `uv run python -m scripts.research.phase_f_rehearsal` (temporary lab)
- `make check`, `git diff --check`, `uv run mkdocs build --strict`
- Ledger directory holds 13 files; chain head `44a22a3d…` unchanged
- `shasum -a 256` over frozen-fit directories and forecast parquet files matches the notes
- Forecasts recomputed into a scratch directory from `rebuild-a` with the remediated code give identical data hashes
- No `ratings-lab/v1/phase-f/` directory exists

## Handoff/amendments

Approved; implement on the branch above. Stop conditions are listed under constraints. No amendments yet.

## Results

Pending; filled in at the end of implementation.
