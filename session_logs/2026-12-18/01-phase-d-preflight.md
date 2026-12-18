# Phase D expected-score selection — contract, preflight, look 11 and export

## TL;DR

- **Worked on** the Phase D contract, the corrected runner, two preflight rounds, the declaration, ledger look 11, reproduction and the parent export.
- **Outcome** The equal blend ½(F3-A + V5) won: team-score MAE 9.303 against V5 9.586 (gain 0.282, interval 0.211 to 0.345), passing E1–E4 and the matched-placebo check (0.067 over its placebo). F3-A failed E2 and E3. Amendment 16 blocks adoption because the placebo blend also clears the V5 gates. V5 stays operational.
- **Plan contract** [Phase D](../../docs/plans/2026-12-18/phase-d-expected-score-selection.md#results-and-decision-december-18-2026)
- **Blockers** None for the export. Phase E and any adoption need separate authorization.
- **Next** Owner decides whether to authorize Phase E on the blend as the frozen research parent.

**tags:** ["research", "v6", "phase-d"]

## Context and decisions

First round (`1b6a661d`) found 81 games per parent with cutoff equal to kickoff. The owner adopted a cutoff one microsecond before the earliest kickoff, accepted the 2015-origin amendment and the FCS suppression, and required the readiness gate in the runner. Second round at `2877dd05`: history and two byte-identical preflights, `ready: true`, zero schema violations, 152 weeks with identical admitted inputs. Declaration `70b24833`, look 11 at the same commit, `report` reproduced all six output hashes. Export stage `phase-d-parent-70b2483344b4`. The ledger now has 11 looks. No holdout, production, Phase E scoring or push.

## Validation

- [x] 237 focused tests; `make check` passes on the integrated tree (web dependencies installed with `make web-install`).
- [x] Both preflights byte-identical; report equals score.
