# Session: 2026 CFP enhanced experience & interactive bracket implementation

## TL;DR

- **Worked On:** Implemented the approved 2026 CFP enhanced experience contract in `.worktrees/cfp-bracket-experience` (`cfp/bracket-experience`): enriched CFP bracket metadata/topology on R2, enhanced `2×2` CFP Games cards with projected/actual scores and winner-disagreement callouts, split Prospective/Retrospective CFP records, fixed zero-edge grading parity, built the centerpiece interactive 12-team bracket (`Games | Bracket`) for desktop and mobile, and added the in-page Matchup Comparison Drawer with strictly verified Week 15 V5 ratings.
- **Outcome:** All acceptance criteria, refinement pass (`ec684779`), local merge into `dev` (`4c3083a4`), `make check`, `make web-e2e` (561 passed, 10 skipped), and desktop/mobile/dark-mode visual QA passed cleanly. Feature worktree and branch cleaned up.
- **Plan Contract:** [`docs/plans/2026-12-20/cfp-enhanced-experience.md`](../../plans/2026-12-20/cfp-enhanced-experience.md) (Status: `Implemented`)
- **Approval / Status:** Owner explicitly authorized local implementation in `.worktrees/cfp-bracket-experience`. No push, deployment, or Production change performed.
- **Blockers:** None.
- **Next:** Owner review of `cfp/bracket-experience`, then merge into local `dev` when ready.

**tags:** ["v5", "cfp", "bracket", "web", "implementation"]

## Context and Decisions

- All 8 existing CFP forecasts, market lines, grades, and retrospective flags in `web/src/data/cfp-2026.json` were preserved numerically identical to `af36672f`.
- V5 ratings remain strictly frozen at Week 15; `verifyWeek15Ratings()` in `web/src/lib/cfp.ts` fails closed to `null` if any rating row is not from `week === 15`, never silently substituting another period.
- Full floating-point precision is preserved for outright winner selection, disagreement detection, lean direction, and grading; rounding occurs only at display time (integers on cards/bracket, 1 decimal in the Matchup Drawer).
- Zero-edge parity in `web/src/lib/cfp.ts` now matches `market_grading.py` `pick_direction()` and `docs/modeling/record_methodology.md` (`away` / `under`, labeled `(tie-break)` in UI).
- Mechanical amendment: placed `CfpMatchupSheet.tsx` under `web/src/components/matchup/` and kept `CfpGameCard.tsx` free of `/teams/[team]` links to honor `web/src/lib/matchup-gate.test.ts`; team page links live in the Matchup Drawer.

## Work Completed

- **Pipeline & R2 data:** Enriched `conf/season/2026/cfp_bracket.json` with verified seeds (`1`–`12`), bowl names, locations, and the 11-slot non-reseeding bracket topology. Extended `src/cks_picks_cfb/season/cfp.py` and `scripts/pipeline/publish_cfp.py` with `enrich_rest_days()` and `build_bracket_topology()`. Ran `--no-odds` refresh on Preview R2 (`lake/cfp/season=2026/projections/sha256=5cfa82580dc999e8332e94dc96e7ffd121729488ee2f4d000cb03b0b6cb22e2a.json`), confirming exact parity of all 8 frozen forecasts/lines/grades.
- **Web core:** Updated `web/src/lib/cfp.ts` and `web/src/lib/cfp.test.ts` with `projectedScores`, `predictedWinner`, `marketFavorite`, `outrightDisagreement`, `cfpRecordByProvenance`, `verifyWeek15Ratings`, `teamBracketPath`, `previousCfpResult`, and zero-edge parity.
- **UI components:**
  - `web/src/components/slate/CfpSlate.tsx` — `Games | Bracket` toggle (`?view=bracket`), split Prospective (`0–0–0`) and Retrospective (`1–3–0` / `3–1–0`) records, `2×2` grid, shared drawer state.
  - `web/src/components/slate/CfpGameCard.tsx` — uncluttered cards showing seeds, actual vs rounded projected scores, winner-disagreement callouts (without implying confidence from edge magnitude), and clean 2-col spread/total bands.
  - `web/src/components/slate/CfpBracket.tsx` — desktop horizontal 12-team SVG-connected bracket with bye tags, championship destination card, and interactive championship-path tracing; mobile snap-scroll round carousel opening on the active round with upstream/downstream links.
  - `web/src/components/matchup/CfpMatchupSheet.tsx` — responsive desktop slide-over / mobile full-screen dialog showing 1-decimal projected scores, full model-vs-market table, verified Week 15 V5 ratings (`RankChip`), rest/bye/previous-round context, and `/teams/[team]` links.
  - `web/src/app/(games)/page.tsx` — wired `view`, serializable `roundHrefs`/`viewHrefs`, and server-side `verifyWeek15Ratings(await getCurrentRatings(2026))` (omitted in `market` mode).

## Files Modified

- `conf/season/2026/cfp_bracket.json`, `src/cks_picks_cfb/season/cfp.py`, `scripts/pipeline/publish_cfp.py`, `tests/test_cfp_projection.py`, `web/src/data/cfp-2026.json`
- `web/src/lib/cfp.ts`, `web/src/lib/cfp.test.ts`
- `web/src/components/slate/CfpSlate.tsx`, `web/src/components/slate/CfpGameCard.tsx`, `web/src/components/slate/CfpBracket.tsx`, `web/src/components/matchup/CfpMatchupSheet.tsx`, `web/src/app/(games)/page.tsx`
- `web/src/test/fixtures/cfp.ts`, `web/e2e/cfp.spec.ts`
- `docs/plans/2026-12-20/cfp-enhanced-experience.md`, `docs/plans/index.md`, `session_logs/2026-12-20/13-cfp-enhanced-experience-implementation.md`

## Validation

- [x] `PYTHONPATH=src:. uv run python scripts/pipeline/publish_cfp.py validate --projection web/src/data/cfp-2026.json` — valid; all 8 frozen forecasts/lines/grades verified identical to `af36672f`.
- [x] `uv run pytest tests/test_cfp_projection.py` — 10 passed.
- [x] `make check` — ruff format/check (706 files), contracts-check, quality-check (32 checks), full pytest suite, `mkdocs --strict`, web lint, typecheck, 585 web unit tests (1 skipped), production build all passed.
- [x] `make web-e2e` — 561 passed, 10 skipped, 0 failed.
- [x] Visual QA screenshots inspected on real data at `1440×900`, `1280×800`, and `390×844` (light & dark) across Games (R1 + R2), Bracket (default + BYU path highlight), and Matchup Drawer (Georgia vs BYU with verified Week 15 ratings) — 0px overflow.
- [x] Integrated into local `dev` via merge commit `4c3083a4` (preserving concurrent V6 work and untracked file `0`); re-ran `make check` (712 files formatted, ruff, contracts, 32 quality checks, full pytest suite, `mkdocs --strict`, web lint, typecheck, 586 unit tests / 1 skipped, production build, 14 noon-dispatch tests) and `make web-e2e` (561 passed, 10 skipped) on integrated `dev`.
- [x] Removed `.worktrees/cfp-bracket-experience` and deleted merged branch `cfp/bracket-experience`.
- [x] `git diff --check` — clean.

## Handoff Notes

- **Resume at:** Inspect `cfp/bracket-experience` in `.worktrees/cfp-bracket-experience`; when ready, merge into local `dev`, push `dev`, and open the `dev` → `main` release PR.
- **Watch out for:** `make web-e2e` leaves a `CFB_UI_TEST_MODE=1` build in `web/.next` (gitignored); do not serve it with `next start` as real data.
