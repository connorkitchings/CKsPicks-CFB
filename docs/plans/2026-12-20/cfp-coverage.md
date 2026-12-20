# 2026 College Football Playoff coverage

- **Status:** In Progress
- **Created:** 2026-12-20
- **Planner:** Sol
- **Approval source:** Owner requested implementation and confirmed `proceed` in the CFP coverage session.
- **Implementation log:** `session_logs/2026-12-20/07-cfp-coverage.md`
- **Commit policy:** Isolated local worktree, merge into local dev after validation; push only when owner confirms readiness.

## Goal and acceptance

Extend Games through the 2026 CFP national championship with V5 spread and total forecasts for confirmed future matchups, available pre-kickoff market comparisons and published final results. Keep a separate CFP record and preserve the final regular-season record. The public slate defaults to the upcoming CFP round, with four round selectors and access to the regular-season archive. No other bowls enter the slate.

## Baseline and constraints

The final regular-season release is documented in [status](../../status.md); its pinned model and final EPA revision supply V5 team states and non-offense offsets. The official bracket is [CFP 2026–27 schedule](https://collegefootballplayoff.com/sports/football/schedule/2026-27). First-round games ended before this work began, so show their results without newly manufactured pregame forecasts. Later rounds use confirmed matchups, final regular-season inputs and the frozen model's existing venue convention; disclose that convention. Markets join after forecasts. Use only live eligible pre-kickoff captures, retain frozen forecasts and grade only eligible picks. Do not change active regular-season release state, V6 research, or weekly automation. R2 remains the durable source, and the site consumes a verified small JSON publication projection. No database migration is required.

## Ordered changes

1. Establish explicit reviewed CFP team pairs, round numbers and kickoff timestamps. Cross-check each against the provider's postseason schedule; reject missing/ambiguous matches and exclude unconfirmed slots. Capture schedules and market quotes immutably, with hash-pinned provenance. Reuse the accepted V5 state and bridge, and preserve earlier forecasts on refresh. Grade eligible saved lines when finals arrive; missing lines and missed pregame forecasts remain null.
2. Publish the compact projection at `web/src/data/cfp-2026.json`. Games selects a CFP round by URL, defaults to the earliest upcoming round, and retains explicit regular-season week URLs. Show the CFP-only record, existing model/market visual conventions, and limitations. Market mode hides forecasts. Avoid links to unserved matchup pages.
3. Prepare the first verified data projection using the reviewed bracket, then validate source and forecast identities, exact results, kickoff and quote cutoffs, and separation from the regular-season record. Repeat the manual refresh for each round as matchups become known.
4. Run the local build and browser gate, rehearse on Preview before production publication, then use the normal owner-approved dev-to-main release process. Keep release identifiers in status only.

## Validation

Focused pipeline unit tests cover bracket filtering, missing lines, frozen forecasts, kickoff boundaries, grading, and repeat refreshes. Web fixtures cover default round, navigation, missing forecast/lines, separate records, market-only mode, and regular-season access. Run `make check`, `make web-e2e`, and `git diff --check`; check desktop and mobile. Validate the live candidate independently against the official bracket. A failed capture or verification leaves the previous publication available.

## Handoff and amendments

The plan is authorized for local implementation. Production publication remains subject to owner-approved release and Preview rehearsal. Manual round refresh is deliberately limited to 2026 CFP. Record any material conflict before changing the agreed behavior.

## Implementation evidence

Local implementation and real-data rehearsal completed on 2026-12-20. Four quarterfinal forecasts and eight market targets were verified against the official eight-game bracket and reproduced exactly from the pinned V5 inputs. All 560 executed browser tests passed (10 skipped). The full Python suite had one unrelated V6 rehearsal test failure on the original worktree; the concurrently corrected assertion passed after integration with all CFP tests. Strict docs, lint, typecheck, web unit tests, production build and dispatcher tests passed. Remote Preview and Production publication remain pending.

### Amendment: Round 1 retrospective backfill (2026-12-20)

Owner approved backfilling the four completed first-round CFP games using strictly pre-kickoff Week 15 final V5 states (frozen 2026-12-13) and CFBD historical lines (`consensus_then_median_v1`), explicitly flagged `retrospective: true`, badged on the Games CFP cards, and included in the separate CFP record. Quarterfinal prospective forecasts and Odds API lines remain frozen and unchanged. Owner also approved pushing `dev` and opening the `dev` to `main` release PR after validation.
