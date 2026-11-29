# Session: V6 research foundation planning

## TL;DR

- **Worked On:** Drafted the implementation contract for five read-only V6 research foundations: a shared scoring module, a hash-chained experiment ledger, the `forecast_parent_v1` schema, an overtime and regulation-margin fact table, and a per-season FBS/FCS crosswalk.
- **Outcome:** Contract saved and added to the plans index. No code was written.
- **Plan Contract:** [`docs/plans/2026-11-29/v6-research-foundation.md`](../../docs/plans/2026-11-29/v6-research-foundation.md)
- **Approval / Status:** Approved by the owner in this session, including two design choices: one immutable ledger object per look, and a dyadic-robust team-clustered standard error.
- **Blockers:** None
- **Next:** Start a fresh Terra task that implements the contract. Prompt is at the end of this log.

**tags:** ["planning", "research", "v6", "ledger", "scoring"]

## Context and Decisions

- The [readiness review](../../docs/planning/v6-probabilistic-readiness-2026-11-29.md) found these five foundations can be built before the 2026-12-13 close without touching the season pipeline; F1–F5, G1 and the holdout runs all depend on them.
- Lab storage (`LocalLabStore`, `R2LabStore.create_once`) is create-once and cannot append, so the ledger stores one hash-chained object per look.
- The probabilistic probe script uses seed `20261129`, clip `1e-9`, sequential RNG consumption across metrics and a reciprocal MDE scale at line 361. The scoring module therefore takes seed, clip and index source as parameters, and a parity test reproduces the recorded P1/P6 values and asserts the corrected MDEs.
- `fbs_involved_games` carries line scores, IDs and per-game classification, so the overtime facts need no new data source. The same frame carries CFBD win probability and Elo, so builders project an allowlist.
- The ten CFBD `/teams` pulls exist locally with recorded SHA-256s and are season-specific, so the crosswalk is built from them.

## Work Completed

- Wrote the contract with five ordered tasks, parity targets, stop gates, scope and forbidden paths.
- Added a row to the open-contracts table in `docs/plans/index.md`.

## Files Modified

- `docs/plans/2026-11-29/v6-research-foundation.md` — new approved contract
- `docs/plans/index.md` — new row in the open-contracts table
- `session_logs/2026-11-29/05-v6-research-foundation-planning.md` — this log

## Validation

- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`

## Amendments and Blockers

- None

## Handoff Notes

- **Resume at:** Task 1 of the contract (`ratings_lab/scoring.py`)
- **Watch out for:** `scripts/research/run_probabilistic_probes.py` is frozen; do not push while a weekly run is in progress or before `dev` is reconciled with `origin/dev`.

Terra prompt:

```text
Use the repository-local implement-plan skill and implement the approved contract at:

docs/plans/2026-11-29/v6-research-foundation.md

Treat it as authoritative. Preserve its architectural decisions, run its validation,
and stop for any material conflict. This request explicitly authorizes implementation.
```
