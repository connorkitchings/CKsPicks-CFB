# Session: Punt and Rally site review and adoption record

## TL;DR

- **Worked On:** Review of puntandrally.com (design, functionality, content) for lessons for the 2027 model and site: text fetch of 11 pages, then a visual pass in Chrome at 1440 px of the analytics pages.
- **Outcome:** Decision record written; three adopted display-only items (per-game accuracy table, gated win probability with straight-up record and calibration table, bias next to MAE) and a market-spread-size split added as an addendum to the JP+ adoption contract. Backlog sections B, D, G and H updated. Documentation only.
- **Plan Contract:** [`docs/plans/2026-11-17/jpplus-review-adoptions.md`](../../docs/plans/2026-11-17/jpplus-review-adoptions.md) (Punt and Rally addendum)
- **Approval / Status:** Owner decisions on 2026-12-07; contract stays Approved and deferred until after the offseason model and methods work.
- **Commit policy:** Commit on local `dev`; no push until the owner says so.
- **Blockers:** None
- **Next:** Owner to confirm or drop the two proposed refinements in the record ("within a touchdown" share and small-sample styling). Otherwise nothing until the offseason model and methods work.

**tags:** ["planning", "web", "review"]

## Context and Decisions

- Decision record: [Punt and Rally site review](../../docs/decisions/2026-12-07-puntandrally-site-review.md).
- The 2026 model is frozen until the 2026-12-13 final close, so no code, data, schema or Production change.
- Visual pass revised three verdicts: P&R's own calibration table is overconfident above 70% and underconfident in toss-ups, which supports gating item F on the variance check; P&R's Regression Watch backtest finds one-score record predictive and turnover margin weak once wins are known, so a luck panel should lead with one-score record; the matchup picker's neutral-site toggle depends on the venue input in backlog B.
- The postgame control and luck view is tied to the existing approved G1 postgame win expectancy research contract (`docs/plans/2026-11-29/g1-postgame-win-expectancy.md`), not to in-game win probability; G1 uses CFBD's postgame win probability only as a benchmark, so the record does not propose displaying it.
- Gate threshold for item F (bins with at least 30 games inside the binomial 95% interval) is a proposed criterion written into the contract; adjust it when backlog A's check is run if the owner prefers another standard.

## Work Completed

- Visual pass of home, Power Ratings, Projection Accuracy, Composite Control, Game Control, Momentum Control, Regression Watch, Rating Tracker, Post-game Win Expectancy, the Hypothetical Matchup picker (not run) and the Georgia team profile. Nothing was clicked beyond navigation; no forms were touched.
- Wrote the decision record, the contract addendum (items C amended, E, F, G), the decision log entry, backlog lines and the `mkdocs.yml` nav link.

## Files Modified

- `docs/decisions/2026-12-07-puntandrally-site-review.md` — findings table, owner decisions, benchmark note
- `docs/plans/2026-11-17/jpplus-review-adoptions.md` — Punt and Rally addendum
- `docs/decisions/decision_log.md` — dated entry
- `docs/planning/offseason-2027-backlog.md` — sections B, D, G and H
- `mkdocs.yml` — nav link to the record

## Validation

- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`
- [x] `docs/status.md` unchanged (no week or release state change)

## Amendments and Blockers

- The phone layout (400 px) was not inspected: two window resizes reported success but the viewport stayed at desktop width. The record says so.

## Handoff Notes

- **Resume at:** Session complete. Implement the addendum with the rest of the JP+ contract after the offseason model and methods work; item F waits for backlog A's interval-calibration check.
- **Watch out for:** Item F must use the point-in-time `predictedSpreadStdDev`; mobile layout invariants in `mobile-slate.spec.ts` and `mobile-matchup.spec.ts`; betting-policy wording.
