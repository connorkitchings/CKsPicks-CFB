# Offseason 2027 backlog

> **Ordering (2026-12-25):** the [project roadmap](project-roadmap.md) now runs three parallel workstreams, merges Steps 1.7 and 1.8 and moves items excluded from Step 1.5 (2015 to 2024 outcomes and quotes, gap closure, CFP identities, unread sources) to its section 8 table. Section G follows roadmap workstream W3.


> **Status (2026-12-22):** This is a candidate backlog. The [project roadmap](project-roadmap.md) governs execution order. The Neon retention item now follows the archive and restore gate, and the [December 22 review](project-review-2026-12-22.md) proposes re-evaluating storage and pipeline architecture on Launch.

Prepared 2026-11-11 as the single list of what to consider in the offseason. Owner decision 2026-11-14: model research starts after the 2026-12-13 final close (previously 2027-01-01), and the earlier order was set in the [direction document](direction-2026-11-14.md); the current order is in the [project roadmap](project-roadmap.md). It is a backlog, not a commitment: nothing here starts before the final close except the start-now work below, and each item that changes model behavior, data lineage, schemas or Production still needs its own contract (`docs/plans/`) and owner approval. Live release and week state stays in [Current Status](../status.md).

## Ground rules

- The 2026 V5 model is frozen for the 2026 continuous record. The 2026 season is the clean holdout for the next model; do not select features, priors or thresholds from 2026 results.
- Diagnostics come before ideas. Start from prediction error, not from betting-result slices. Choosing features or priors from ATS win-rate buckets mixes market evaluation into model selection and breaks the guardrails in [betting policy](../modeling/betting_policy.md) and [evaluation](../modeling/evaluation.md).
- A research contract states its gates before any run: the data years used for development (2021 to 2025), the comparison model (the frozen V5), the metrics and the thresholds that decide adoption.

## Start-now work (2026-11-12)

> **Historical list (noted 2026-12-27):** this is the start-now list as of 2026-11-12, and its time-sensitive wording is from then. Check each contract for its status.

Work that cannot wait for January, each under a Draft contract in `docs/plans/2026-11-12/`:

- [Near-kickoff line capture](../plans/2026-11-12/01-near-kickoff-line-capture.md): closing lines cannot be reconstructed later, so capture them in Weeks 12 to 15 (analysis only, outside the record). Time-sensitive.
- [Pre-registered research protocol](../plans/2026-11-12/02-offseason-research-protocol.md): approved 2026-11-12, written while 2026 is unseen.
- [Score-attribution investigation](../plans/2026-11-12/04-score-attribution-investigation.md): examine each quarantined game and specify a direct repair of the running-score defect (owner direction 2026-11-12: repair, do not keep quarantining). Report: [score-attribution investigation](../modeling/score_attribution_investigation_2026.md) (per-game data and a specified repair rule; adopting it is a separate next-model contract).
  - Status 2026-11-12: investigation implemented and documented ([report](../modeling/score_attribution_investigation_2026.md)). Owner decision: do not fix the running-score problem now; revisit on 2026-11-13. Open items for then: adopt rule R4 plus the quarter-line check as the next-model rule (and re-derive the 2025 terminal table and priors), a play-text points ledger for the four unresolved games, whether to raise the feed defect with CFBD, and why game `401858279` is quarantined without a score-exception entry.
- [Prediction-error diagnostics](../plans/2026-11-12/03-prediction-error-diagnostics.md): section A below, as a contract.

Also scheduled:

- **2026 holdout replay readiness** ([contract](../plans/2026-11-12/05-holdout-replay-readiness.md)). Verified 2026-11-18 (Task 1, read-only): all 12 revision manifests (`w7_v1` to `w12_v2`) pass pin validation and a full input load from their git-restored exceptions version (`scripts/research/verify_2026_manifest_pins.py`); the checksum mismatch only occurs against the in-place edited working file. The read-only export tool exists (`scripts/research/export_2026_holdout.py`); running it is Task 4, after the 2026-12-13 final close. Version the score-exceptions file per manifest from 2027, and after the 2026-12-13 final close export one frozen holdout table (pre-kickoff inputs per week, outcomes, captured lines) with hashes, so a candidate can be scored on 2026 once at the original information time.
- **Research bucket.** Provision the private research bucket and `CFB_R2_LAB_*` credentials (owner action in Cloudflare) so the ratings-lab CLI runs without the local-output exception, then re-baseline the closed V6 tournament (`RETAINED_AS_BENCHMARK`) as the benchmark that candidates are compared against alongside V5.

## A. Prediction-error diagnostics (read-only, first)

Output: a report under `docs/modeling/`, no model change. Contract: [2026-11-12/03](../plans/2026-11-12/03-prediction-error-diagnostics.md). Report (development view only): [prediction-error diagnostics, 2021 to 2025](../modeling/prediction_error_diagnostics_2021_2025.md). It includes site class, conference and a totals over-prediction diagnostic; only a true partial-quarantine re-estimation remains open (it needs the V5 control replay).

- Margin and total residuals for 2021 to 2025 as the development view and 2026 as a separate monitoring view.
- Mean absolute error and bias by week of season, rating-gap size, totals regime (low, mid, high), conference group and home or neutral site.
- Interval calibration: do stated variances cover outcomes at the stated rate, by the same splits.
- Early-season behavior: how fast preseason priors are replaced by in-season evidence, and the error cost of Weeks 0 to 4.
- Totals model separately from the spread model.
- Sensitivity of narrow matchups to the partial-quarantine policy (finding of the [V5 ratings audit](../modeling/v5_offense_defense_ratings_audit_2026.md)).

## B. Model research candidates (each needs a pre-registered contract)

Chosen only after section A shows where the error is; the likely areas are:

- Preseason priors and the early-season blend.
- The totals model.
- Venue as a model input: the forecast hard-codes every game as home (`home_host=1.0`, `venue_unknown=True`), while the diagnostics show neutral-site margin bias of -4.32 points; the venue data is already stored (`fbs_involved_games`, `game_venues`). Not market-derived, so allowed.
- Measurement refinements: the garbage-time rule for the Net success rate (the analysis in `session_logs/2026-11-09/06-nsr-keep-garbage-time-impl.md` points to a flat margin cut of about 24 points; the owner kept the current rule for 2026, so this is a candidate for the next model version, which needs a stored column and a release), turnover margin, and the historical EPA replacement.
- Offense-evidence input: whether adjusted yards per play (or EPA per play) predicts future scoring better than adjusted points per possession, per the [adjusted YPP predictive diagnostic](../plans/2026-11-19/adjusted-ypp-predictive-diagnostic.md) (Draft); the display side is [specified here](../plans/2026-11-19/yards-per-play-display.md).
- Rating-system structure questions raised by the audit, once its original-artifact verification can be completed.
- Sequencing for all of the above: the [V6 research program](v6-research-program.md) (proposed; families, evidence standard, phases).
- Roster-based prior inputs from the [Punt and Rally review](../decisions/2026-12-07-puntandrally-site-review.md): portal-adjusted returning production and roster talent as candidate inputs to the preseason prior (not market-derived, so allowed); selection stays under the pre-registered protocol.
- Background reading, no commitment: the [V6 methodology survey](../research/v6-methodology-survey-2026-11.md) (rating systems, totals structure, evaluation decisions, input feasibility).

## C. 2027 rollover readiness

- Preseason priors and the new 2027 manifests and request inventory.
- A Week 0 rehearsal on Preview, with the weekly automation disabled for Production until it passes (as in 2026).
- Re-check `FINAL_REGULAR_WEEK` and the season calendar for 2027 (and the end-of-season state from the [2026 contract](../plans/2026-11-11/regular-season-end-state.md)).
- Restore or re-capture the original prepared artifacts the ratings audit could not verify, and keep them retained.
- Confirm provider credentials, quotas and the Odds API budget for the season.

## D. Postseason

Full postseason support, beyond the separate [2026 CFP coverage](../plans/2026-12-20/cfp-coverage.md), if wanted: the provider files bowls and the College Football Playoff under a separate season type with restarting week numbers and staged matchups, so it needs multi-stage cutoffs, week mapping and week selectors on the site. Decide first whether the official record should include postseason games at all.

A hypothetical-matchup tool (any two teams, as on Punt and Rally; [review](../decisions/2026-12-07-puntandrally-site-review.md)) belongs here: it must reproduce the V5 forecast exactly, and a neutral-site option depends on the venue input in section B.

## E. Deferred data backlog

From [Current Status](../status.md#deferred-backlog): historical EPA replacement, the six quality follow-ups, scoring and descendant recertification, the 2025 matchup backfill, the turnover-margin factor for the matchup card, and non-monotonic play-by-play score repair ([known issues](../data/known_issues.md)).

Recovery backup from the 2026-10-28 worktree cleanup (owner decision 2026-11-11: keep it all for now). It lives outside the repository at `.worktrees/cleanup-backups/2026-10-28/data-architecture-roadmap/` in the owner's checkout:

- `branches.bundle` (restore a branch with `git fetch <bundle> refs/heads/<branch>:refs/heads/<branch>`; tips are listed in its `manifest.json`). Two preserved branches are not on `dev`: `worktree-connorkitchings-data-architecture-blueprint-review` and `codex/graph-correctness-fixes` (its helper `optionalChartWeeks` is absent from `dev`; the Graphs repairs shipped through #14 and #15, so it is probably superseded, but that was not verified).
- The blueprint review (`docs/planning/data_architecture_blueprint_review.md` on that branch, dated 2026-10-24, non-authoritative) lists blueprint claims the code does not support, missing storage and performance design, existing assets the blueprint ignores, and unsequenced data defects. Restore it as a non-authoritative document with the first offseason data contract, after reading it against the 2026-10-29 blueprint revision.
- `incremental-close-week-private.tar.gz` holds old Preview rollover artifacts and the 2026-10-02/03 investigation backups (6 MB, 74 files). Its `.env` entry is empty and a text scan found no credentials, though the scan cannot see inside parquet files. Keep it until the EPA replacement and 2025 matchup backfill are scoped; do not commit or publish it.

## F. Operations and resilience

- ~~Production rollback drill~~ Done 2026-11-18 (rolled back to the Week 11 release and forward again; evidence in `session_logs/2026-11-18/02-rollback-drill-and-near-kickoff-enable.md`).
- **Neon release retention and provenance review** ([2026-11-18 repository review](../plans/2026-11-18/repo-review-and-offseason-engineering.md)): the supported prune path follows [roadmap Steps 1.6–1.8](project-roadmap.md), including a matching R2 restore receipt, active and rollback-target protection and verified trigger safety. The December 7 and 13 emergency prune records remain historical evidence. Launch was purchased on December 22, so the former 1 GB Free-plan target and proposed downgrade test are superseded. Measure usage, retention and recovery economics before changing projection storage. Repeated per-row provenance optimization is a candidate only if integrity, lineage, measured savings and query parity justify it. See the [project review](project-review-2026-12-22.md).
- **Season `prepare` runtime optimization** ([2026-11-18 repository review](../plans/2026-11-18/repo-review-and-offseason-engineering.md)): pre-index `teams_by_game` and `usable_by_game` in `src/cks_picks_cfb/forecast/offsets.py` to remove ~460,000 inner-loop pandas DataFrame boolean scans per `prepare` run, and key `measurement-cache` in `src/cks_picks_cfb/season/inputs.py` and `scripts/pipeline/refresh_score_exceptions.py` on the five pinned input dataset hashes plus a SHA-256 of the measurement source files (instead of git `HEAD` `code_sha`) so the manifest commit in `weekly_automation.py` does not force `build_measurements` to execute twice. Gate on 100% byte-identical `serving-projections.json` SHA-256 against a certified 2026 manifest.
- **Per-manifest score-reconciliation exceptions and Stage 1a safeguards** ([Stage 1a](../plans/2026-10-28/01-data-architecture-operational-safeguards.md), [holdout replay readiness](../plans/2026-11-12/05-holdout-replay-readiness.md)): deferred until after the 2026-12-13 final regular-season close so `weekly_automation.py` and `refresh_score_exceptions.py` stay untouched during Weeks 13–15.
- Review how many Sunday and Monday slots the scheduler missed in 2026 and whether the backup slots are enough.
- Automation commits made with `GITHUB_TOKEN` do not trigger CI; add an in-workflow post-commit verification step (`contracts/validation.py` + focused season/manifest pytest checks) in `weekly-season-update.yml`, and add refusal guards to legacy `Makefile` targets (`team-stats`, `matchup-data`, `prepare-week`, `promote-silver`).
- Unused market-quotes catalog version and other small cleanups listed under Open items in the status page.

- **Deferred dependency audit findings** (reviewed 2026-12-28 from CI on `455e239c`). No applicable exposure was identified in current usage. The `cross-spawn` and `semver` findings are fixed in `web/package-lock.json`.
  - `pillow` 13.0.0 in `uv.lock` (`CVE-2026-137940`, moderate, via `matplotlib`): no fixed release yet, so the Python audit job stays red. Revisit when 13.1.0 is released and no V6 stage is part-way through, then run `uv lock --upgrade-package pillow` alone; later stages hash the whole `uv.lock` into their identity.
  - `minimatch` 10.2.5 (moderate, ESLint only): revisit at the next Next.js / `eslint-config-next` upgrade.
  - `esbuild` 0.18.20 (moderate, via `drizzle-kit`, used by `db:studio`): revisit when `drizzle-kit` drops `@esbuild-kit`, or remove `drizzle-kit` if `db:studio` is no longer used.
  - `ws` 8.21.0 in `ops/noon-dispatch` (high, via `wrangler`, local `wrangler dev` only; CI does not audit this lockfile): upgrade `wrangler` before the next Worker change, deploy or `wrangler dev` session, and run `npm audit` there.
  - Audit policy: both CI audit jobs stay non-blocking. Review a new failure before each `dev` to `main` release; act promptly if it is high or critical and reachable in production or the weekly job.

- **Two PostgreSQL tests never run in CI** (2026-12-28): `tests/test_build_season_revision_postgres.py` skips as a whole file in the general Python job, which has no PostgreSQL binaries. Moving it to the database job (and its zero-skip check) is a separate change.

- **Implicit laboratory defaults in manual research scripts** (2026-12-27, not reached by current tests): `run_prediction_error_diagnostics.py`, `run_score_attribution_investigation.py`, `audit_polarity_and_continuity.py` and `re_evaluate_checkpoint.py` in `scripts/research/` fall back to the laboratory in the home folder. In the first two, an empty `CFB_LAB_LOCAL_ROOT` resolves to the current directory instead. Require an explicit, non-empty root.

- **History follow-ups from the `0032` work** (2026-12-26, none blocking): the `0031` views `history.forecast` and `history.coverage_matrix` take minutes on the full ledger and need rework before any consumer reads them; `--restricted 0032 --target local` trusts any loopback host, so consider refusing owner or migrator logins; `binding_from_increment` does not recheck appended games against the increment's schedule keys (the plan stage does); disposable clusters print a harmless libpq `password file "/dev/null"` warning.

## G. Site and product

- **Initial historical coverage milestone (owner direction, 2026-12-22):** keep the current season as the default; support complete 2025 football analytics with clearly labeled point-in-time reconstructed predictions and complete 2026-to-date coverage where verified. Add earlier seasons incrementally. The game coverage inventory, methodology and certification gates precede the historical publication contract. See the [project review](project-review-2026-12-22.md). The implementation schedule remains subject to the roadmap and owner approval.

- Small fixes from the final site review: all closed in PR #39 (`a7d03f2d`, site v2.0.0), including the 404 theme application fix (`66ce7294`), short team names in the forecast card, and the Bye row on team schedules.
- Web read performance ([contract](../plans/2026-10-29/01-web-read-performance.md), expanded 2026-11-18 with PostgreSQL double-referenced CTE materialization fixes in `tie-sql.ts`, `getCurrentRatings` and `prediction_grades` joins, plus lazy `/stats` chart loading).
- [JP+ site review adoptions](../plans/2026-11-17/jpplus-review-adoptions.md): approved 2026-11-17 and deferred until after the offseason model and methods work.
- [Punt and Rally site review](../decisions/2026-12-07-puntandrally-site-review.md) (2026-12-07): per-game accuracy table, gated win probability with straight-up record and calibration table, and bias next to MAE, added as an addendum to the JP+ contract under the same deferral. A close-game-luck panel for team pages (one-score record first, turnover margin second) is deferred with the turnover-margin item.
- Content and explainability. Owner decision 2026-11-11: the site is primarily an analytics site, and market comparison and bet finding are a central spoke of that analytics wheel, so betting views are part of the analytics product rather than a separate tool. Weigh model research against explainability and market-comparison content on that basis.

## H. Deferred modeling work

- **In-game win probability** (deferred 2026-11-29, owner confirmed deferral 2026-11-29; see [probabilistic modeling research](../research/probabilistic-modeling-2026-11.md)). Stage 1: a historical play-state model (score difference, time remaining, down, distance, yards to goal, possession, timeouts, with a pregame-strength prior from the V5 margin forecast), fit on earlier seasons and scored on 2022 to 2025 against CFBD's per-play win probability. Stage 2: a live play-by-play feed. Stage 3: serving and UI. Data readiness (probe P5, completed regular-season games, 2022 to 2025): period, clock, down, distance, yards to goal and both scores are 100% populated; timeouts are 99.6 to 99.8% in 2022 to 2024 and 94.1% in 2025; `ppa` is about 75% populated; overtime is derivable from `period >= 5`. Out of scope until after the 2026-12-13 close and an approved contract. Related product idea from the [Punt and Rally review](../decisions/2026-12-07-puntandrally-site-review.md): a postgame "control and luck" view (post-game win expectancy per game, expected wins versus actual wins). It needs no in-game model: its model is the approved [G1 postgame win expectancy](../plans/2026-11-29/g1-postgame-win-expectancy.md) research, where CFBD's postgame win probability is the benchmark only, not a display source.
