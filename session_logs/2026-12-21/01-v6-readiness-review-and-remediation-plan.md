# Session: V6 Phase F readiness review and remediation plan

## TL;DR

- **Worked On:** Outcome-blind readiness review of the frozen Phase F state, then a remediation plan.
- **Outcome:** Frozen state intact; the pre-declaration rules had seven gaps. Owner approved the remediation.
- **Plan Contract:** [`docs/plans/2026-12-21/v6-pre-declaration-remediation.md`](../../docs/plans/2026-12-21/v6-pre-declaration-remediation.md)
- **Approval / Status:** Approved by owner message 2026-12-21.
- **Next:** Implement on `connor/v6-pre-declaration-remediation`.

**tags:** ["research", "phase-f", "v6", "review"]

## Findings

Intact: the ledger holds 13 entries with an unbroken hash chain; forecast data hashes `5f9fc3f6…` (game) and `a14b4e58…` (team), fit manifests `68867e9c…` and `c52287d1…`, inputs manifest `edda1b11…`, forecast manifest `090f2df2…` and `protocol.yaml` `6f964138…` match their records.

Gaps: the 0.10 tolerance never binds in the pass rule; scoring code and outcome source are not bound to the declaration; required reports (sensitivity, SPA and MCS) are missing; B lacks amendment 18's MAE non-regression; no parity check between reconstructed and served V5; no anchor of real-data R0 and E2 wiring against registered results; Task 5b session logs are missing.

## Decisions

Holm substitution for the control; stack and B reported, never adoptable; `add_plc` and `B_perm` excluded; literal amendment 19 precedence; 445-game population with existing rulings locked.
