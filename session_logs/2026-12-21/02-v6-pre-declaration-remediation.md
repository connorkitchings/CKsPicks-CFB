# Session: V6 Phase F pre-declaration remediation

## TL;DR

- **Worked On:** Remediated the pre-declaration gaps found by the readiness review: decision rules, declaration binding, outcome loader, served-V5 parity gate, 2025 wiring anchors, Task 5b logs.
- **Outcome:** Machinery and rehearsal pass; R0 and E2 anchors pass at zero gap; **the V5 parity gate FAILS on Week 14** and weeks 10-13 and 15 need owner or Codex acceptance. The declaration is not built and nothing was scored.
- **Plan Contract:** [`docs/plans/2026-12-21/v6-pre-declaration-remediation.md`](../../docs/plans/2026-12-21/v6-pre-declaration-remediation.md)
- **Approval / Status:** Owner-approved 2026-12-21. Commits on `connor/v6-pre-declaration-remediation`, merged into local `dev`; not pushed.
- **Blockers:** Week 14 parity mismatch (game `401869534`); owner or Codex acceptance of tier B evidence.
- **Next:** Owner decisions listed in the contract results.

**tags:** ["research", "phase-f", "v6", "remediation"]

## Work

- Machinery (`phase_f_machinery.py`): candidate-level 0.10 gate; `scientific_confirmation`, `adoption_eligibility`, `operational_status` blocks; B MAE non-regression; sensitivity, SPA and MCS reports; declaration binds machinery, loader, protocol and source-spec hashes plus a `decision_rules` block; `score()` verifies everything and runs a key-only preflight before the started marker.
- Loader (`phase_f_outcomes.py`): synthetic only; never run on real data.
- Parity gate (`phase_f_v5_parity.py`) and anchors (`phase_f_wiring_anchors.py`) run against real prediction and 2025 registered data; no 2026 finals, grades or scores read.
- Implementation done by four parallel workers, integrated and validated in the main session.

## Decisions taken in implementation

- `score()` and `evaluate()` take a `teams` frame (`game_id`, `home_team`, `away_team`) from the hash-pinned pregame inputs, because game forecasts hold no team ids; it is bound only through the inputs manifest hash.
- The real environment needs `forecast_dir` so the forecast and inputs manifests are re-verified at scoring time.
- The E2 anchor compares to the pinned measurements frame; the look-13 structure content hash was not recomputed.

## Validation

See the contract results section.
