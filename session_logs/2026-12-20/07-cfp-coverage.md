# Session: 2026 CFP coverage

## TL;DR

- **Worked On:** Separate V5 CFP forecasting and Games publication.
- **Outcome:** Implemented four round selectors, a separate record, four verified first-round results and four quarterfinal forecasts with spread and total lines.
- **Plan Contract:** [`docs/plans/2026-12-20/cfp-coverage.md`](../../docs/plans/2026-12-20/cfp-coverage.md)
- **Approval / Status:** Owner authorized implementation and confirmed proceeding. Local implementation is complete and merged into dev. Preview rehearsal and Production release are pending.
- **Blockers:** Remote Preview and Production publication await the normal owner-approved release process.
- **Next:** Owner review and the normal dev push / Preview rehearsal / production release PR.

**tags:** ["v5", "cfp", "web", "publication"]

## Context and Decisions

- The 2026 regular-season close remains the official V5 record. CFP uses final regular-season states, unchanged frozen bridge and earlier-only offsets. The venue convention stays as fitted. The CFP record uses latest eligible consensus/median market lines and excludes games with missing prospective forecasts or lines from grading.
- Verified the first two rounds against the [official CFP schedule](https://collegefootballplayoff.com/sports/football/schedule/2026-27) and the live CFBD postseason schedule. First-round games had finished before implementation, so only their scores are published. Quarterfinals have prospective paired forecasts and lines.
- The public projection is a small JSON file backed by hash-pinned immutable R2 evidence. No Neon schema changes, active release changes, V6 data or research changes were made. Refreshes use the official confirmed bracket and preserve previous forecasts.

## Work Completed

- Implemented the isolated CFP pipeline, official bracket cross-check, immutable R2 capture and projection, pre-kickoff market eligibility and settlement, and manual refresh commands.
- Implemented the Games CFP view, round navigation, separate playoff record, forecast/market display and access to the regular-season archive; market-only publication hides all forecast-derived information.
- Updated the website version to 2.1.0 with changelog, docs and runbook.
- The live refresh succeeded using Preview R2 credentials. R2 projection readback and exact reproduction of all four forecasts from pinned Week 15 V5 inputs passed. Independent bracket check confirmed eight games, four official finals, four prospective forecasts and four of four spread/total lines.

## Files Modified

- `conf/season/2026/cfp_bracket.json`, `scripts/pipeline/publish_cfp.py`, `src/cks_picks_cfb/season/cfp.py`, `tests/test_cfp_projection.py` — CFP ingestion, preparation, verification and reviewed bracket.
- `web/src/data/cfp-2026.json`, `web/src/lib/cfp.ts`, `web/src/components/slate/CfpSlate.tsx`, Games page, fixture and test changes — public playoff projection and slate.
- `docs/ops/weekly_runbook.md`, `docs/modeling/record_methodology.md`, plan and index, `web/README.md`, `CHANGELOG.md`, version manifests — operational documentation and release metadata.

## Validation

- [x] Seven focused CFP Python tests and scoped Ruff checks.
- [x] CFP projection validation, independent official schedule/final checks, and exact R2 readback/reproduction.
- [x] Web lint, typecheck, unit tests and five targeted browser tests.
- [x] Ruff, contract/quality registry checks, strict MkDocs build, web lint/typecheck, 581 web unit tests (1 skipped), non-fixture production build, and 14 dispatcher tests.
- [x] Full Python suite on the original worktree: 4,828 passed, 21 skipped, one pre-existing V6 rehearsal assertion failed. Concurrent dev commit `145e2055` independently corrected that assertion before integration. After merge, the repaired assertion and all seven CFP tests passed (8 passed). A full post-merge `make check` was not repeated.
- [x] `make web-e2e` — 560 passed, 10 skipped in an isolated temporary copy with the same source and fixture build.
- [x] Real CFP projection rendered and inspected at desktop and phone widths in local Chromium; no horizontal overflow.
- [x] `git diff --check`.

## Amendments and Blockers

The first live capture attempt failed at CFBD SDK camelCase aliases before the paid market request. Explicit SDK field-name serialization corrected the error and the refresh succeeded. Preview and Production release remain pending owner approval and release process. The only full-suite failure was in the pre-merge V6 worktree, and the corrected test passed on merged dev.

## Handoff Notes

- **Resume at:** Review the local 2.1.0 candidate, then use the normal dev push / Preview rehearsal / release PR workflow when authorized.
- **Watch out for:** The first-round scores are ungraded. The CFP projection is refreshed manually each round; no weekly automation reactivation is needed.
