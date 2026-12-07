# Session: V6 increment 3, measurement contract readied for scoring approval

## TL;DR

- **Worked On:** turned the Increment 3 brief into an approval-ready contract. No candidate fit, outcome comparison or ledger look.
- **Outcome:** the contract now traces each measurement to pinned fields and freezes the point-in-time construction, comparison, decision rules, controls and single-look ledger plan. It absorbs the adjusted-YPP Stage A. Clock tempo is flagged as unsupported by the pinned inputs.
- **Plan Contract:** [`docs/plans/2026-12-02/repeatable-signals-brief.md`](../../docs/plans/2026-12-02/repeatable-signals-brief.md)
- **Approval / Status:** Ready for scoring approval. Execution waits for the verified December 13 close and explicit owner approval.
- **Blockers:** None for the design. The owner settled the three decisions on December 3 (see Amendments and Blockers).
- **Next:** scoring approval after the verified December 13 close, then the runner and preflight receipts.

**tags:** ["research", "v6", "measurements", "contract"]

## Context and Decisions

- **Data location.** The local mirror has Silver `byplay` only for 2021–2026, under `output/score-attribution/`. The pinned historical `byplay` and `drives` partitions are in the Preview lake, named by content SHA in the rebuild's Silver summary (`06aa324f…`). The November drive sample read those same partitions (its `inputs.json` names the same summary and rebuild root). The contract adds a read-only mirror step as preflight receipt 1.
- **Clock tempo is not supported.** A read-only schema check of the pinned 2015 Silver `drives` partition (32,357 rows, schema only inspected) found no clock fields, and `byplay` has none either. Silver `plays` is not pinned.
- **Reused machinery:**
  - The adjuster is `charts.adjusted_epa.adjust_team_game_values`: venue fit, then V5's 4-pass `adjust_possession_history`.
  - Plays, drives and points use V5's play filter and possession ledger.
  - Cutoffs and availability use Increment 2's rule.
- **Disjointness.** Inputs come from earlier weeks and targets from the cutoff week onward. The target's opponent levels come from a fit that excludes the focal team's games.
- **Seasons.** 2015 is training only. 2016–2017 are descriptive only (Amendment 10). 2018, 2019 and 2021 decide. 2022–2025 are never read.
- **Repeated rows.** Uncertainty comes from a team-season cluster bootstrap; conference-season clusters are a sensitivity check. Holm correction runs across 14 measurement × unit pairs.
- **Control.** The permutation runs within season, checkpoint and unit, which carries Increment 2's lesson about schedule composition.

## Work Completed

- Rewrote `docs/plans/2026-12-02/repeatable-signals-brief.md` as the approval-ready contract.
- Marked adjusted-YPP Stage A superseded (no separate look) and Stage B replaced by the Increment 4 path.
- Updated the roadmap Increment 3 and exposure rows and the plan index.

## Files Modified

- `docs/plans/2026-12-02/repeatable-signals-brief.md`: the contract.
- `docs/plans/2026-11-19/adjusted-ypp-predictive-diagnostic.md`: status and supersession notes.
- `docs/planning/v6-roadmap.md`, `docs/plans/index.md`: status rows.

## Validation

- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`

## Amendments and Blockers

- **Owner design decisions, December 3, recorded in the contract:**
  - finishing drops only the affected game, with coverage reported under both rules and a final-score comparison of included and excluded games
  - clock tempo is deferred until a historical clock source is pinned
  - δ = 0.01, with close taking precedence over nominate
- The integrity checks stay in force.

## Handoff Notes

- **Resume at:** scoring approval after the verified December 13 close. Then implement `scripts/research/repeatable_signals.py` and run preflight receipts 1–5.
- **Watch out for:**
  - Read the drive audit with a `season <= 2021` filter; it also holds 2022–2025 rows.
  - `ppa` comes from a provider model with an undocumented training window.
