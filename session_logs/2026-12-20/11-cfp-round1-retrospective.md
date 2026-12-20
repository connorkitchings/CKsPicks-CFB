# Session: CFP Round 1 retrospective backfill and release

## TL;DR

- **Worked On:** Audited 2026 CFP coverage, backfilled the four completed first-round games retrospectively from pre-kickoff Week 15 V5 states and CFBD closing lines, badged them as retrospective, included them in the CFP record, and prepared the `dev` → `main` release PR.
- **Outcome:** Updated `web/src/data/cfp-2026.json` (`sha256=ec04ef8c25ff790e191ab87e81f4b3614ea36a80aee3cbe0823f01fcfc669cdc`), preserved all four Quarterfinal forecasts and Odds API lines unchanged, and updated the CFP slate UI to badge retrospective picks.
- **Plan Contract:** [`docs/plans/2026-12-20/cfp-coverage.md`](../../plans/2026-12-20/cfp-coverage.md) (amended 2026-12-20)
- **Approval / Status:** Owner explicitly approved including retrospective Round 1 picks in the CFP record, pushing `dev`, and opening the `dev` → `main` release PR.
- **Blockers:** None.
- **Next:** Merge the `dev` → `main` release PR with a merge commit (not squash/fast-forward) so Vercel deploys v2.1.0 to Production.

**tags:** ["v5", "cfp", "web", "release"]

## Context and Decisions

- The Week 15 final V5 state (frozen 2026-12-13) strictly precedes Round 1 kickoff (2026-12-19 UTC).
- CFBD historical betting lines (DraftKings and Bovada, `consensus_then_median_v1`) were available for all four Round 1 games.
- Each backfilled game is explicitly flagged `retrospective: true`, badged `Retrospective` on the Games CFP cards (hidden in market-only mode), and counted in the separate CFP record.
- Quarterfinal prospective forecasts and Odds API lines remain frozen and unchanged.

## Work Completed

- Added opt-in retrospective backfill support to `src/cks_picks_cfb/season/cfp.py` (`forecast_games`, `match_quotes`, `project_games`, `validate_projection`) while keeping strict pre-kickoff guards intact for non-retrospective games.
- Added `--retrospective-cfbd-lines` / `--retrospective` options to `scripts/pipeline/publish_cfp.py`.
- Executed the live R2 backfill using Preview R2 credentials:
  - Capture: `lake/cfp/season=2026/captures/sha256=b1f6574d572683086cdf38b9d2ce7ad34ee7b3dd8eb9cab4dd9979cbe95398c5.json`
  - Projection: `lake/cfp/season=2026/projections/sha256=ec04ef8c25ff790e191ab87e81f4b3614ea36a80aee3cbe0823f01fcfc669cdc.json`
- Round 1 retrospective results (spread 1–3–0, total 3–1–0):
  - Indiana 21 @ BYU 31: pred `+2.12` / `52.42`, line `-1.5` / `43.75` → win / win
  - Iowa 25 @ Tennessee 24: pred `+5.67` / `52.43`, line `-3.5` / `37.25` → loss / win
  - Boise State 18 @ Texas 44: pred `+12.83` / `55.38`, line `-19.25` / `51.5` → loss / win
  - Texas Tech 33 @ Miami 35: pred `+9.57` / `57.33`, line `-8.5` / `61.5` → loss / loss
- Updated `web/src/lib/cfp.ts` and `web/src/components/slate/CfpSlate.tsx` to badge retrospective picks and disclose the backfill in the predictions-mode info notice.

## Files Modified

- `src/cks_picks_cfb/season/cfp.py` — opt-in retrospective flag and provenance guards.
- `scripts/pipeline/publish_cfp.py` — `--retrospective-cfbd-lines` and `--retrospective` CLI support.
- `web/src/data/cfp-2026.json` — backfilled Round 1 retrospective data; Quarterfinals unchanged.
- `web/src/lib/cfp.ts`, `web/src/components/slate/CfpSlate.tsx` — `retrospective` badge and notice.
- `tests/test_cfp_projection.py`, `web/src/test/fixtures/cfp.ts`, `web/e2e/cfp.spec.ts` — retrospective coverage.
- `docs/plans/2026-12-20/cfp-coverage.md` — amendment documenting owner approval.

## Validation

- [x] `uv run pytest tests/test_cfp_projection.py` — 8 passed.
- [x] `npm --prefix web run lint` — passed.
- [x] `npm --prefix web run typecheck` — passed.
- [x] `npm --prefix web run test:publication` — 581 passed, 1 skipped.
- [x] `publish_cfp.py validate --projection web/src/data/cfp-2026.json` — valid.
- [x] `ruff check` & `ruff format --check` on touched Python files — passed.
- [x] `uv run mkdocs build --strict` — passed.
- [x] `CFB_UI_TEST_MODE=1 npm --prefix web run build` and `(cd web && npx playwright test e2e/cfp.spec.ts)` — 2 passed.
- [x] `git diff --check` — clean.
- [ ] Full `make pre-push` runs automatically on `git push origin dev`.

## Amendments and Blockers

Pre-existing untracked file `0` in repo root was left untouched and not staged.

## Handoff Notes

- **Resume at:** Merge the `dev` → `main` release PR (using a merge commit, not squash/fast-forward) to deploy v2.1.0 to Vercel.
- **Watch out for:** Quarterfinal games are unchanged prospective picks; Round 1 games are badged `Retrospective` and included in the CFP record.
