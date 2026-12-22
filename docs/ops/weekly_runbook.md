# Weekly Operational Runbook

> **The primary recurring operational guide for CFB Model V5.**
>
> Supersedes manual multi-stage patch pipelines. The single operational entry point for preparing, rehearsing, and activating atomic weekly releases is `scripts/pipeline/run_season.py`. The legacy `make weekly`, `publish-week`, `freeze-week` and `close-week` targets are removed and exit with an error.

---

## Architecture Overview

1. **Chronological Season Engine (`run_season.py`)**:
   - Reconstructs the 2026 season from Week 0 through completed weeks using pre-week observations only.
   - Computes point-in-time ratings, predictions, lines, edges, and grades.
   - Enforces the recorded projection set's strict verification rules (`season_verification_v2`; 32 checks for new `resume_v1` candidates, which include the `charts_v2` checks).
2. **Fixed-Schema Atomic Releases (Migration 0025)**:
   - Staging is completely isolated from live serving.
   - Activation checks owner policy, expected prior release, candidate verification, and readback hash consistency.
   - Single atomic transaction switches release status and populates `season_release_*` tables.
   - Web application queries resolve through the active release context, ensuring 100% atomic cutover across all views.

---

## Environments

| | Preview | Production |
|---|---|---|
| Neon branch | `preview-2026` (durable 2026 Preview branch) | production branch (separate from `preview-2026`) |
| Pipeline login (stage + activate releases) | `cks_preview_pipeline` | `cks_prod_pipeline` |
| Owner/migrator login (migrations, rollback) | `cks_preview_migrator` | owner/migrator URL (see [Owner credential](#owner-credential)) |
| Web login (read-only, Vercel) | separate read-only web credential | `cks_prod_web` |
| Local wrapper | `zsh scripts/ops/with_preview_env.sh` | `zsh scripts/ops/with_production_pipeline_env.sh` (pipeline), `zsh scripts/ops/with_production_owner_env.sh` (owner) |
| `CFB_ARTIFACT_ENV` set by wrapper | `preview` | `production` |
| R2 credential set | `CFB_R2_PREVIEW_*` | `CFB_R2_*` |

- **Pipeline and owner credentials** live in the local macOS Keychain and are injected by the wrappers; never copy them into the repository, Vercel, shell history or logs. Vercel receives only the separate read-only web `DATABASE_URL`. `with_preview_env.sh` sets `PREVIEW_DATABASE_URL` (pipeline role) and `DATABASE_URL` (migrator role, for migrations only). Never use a pipeline or migrator connection in Vercel.
- **Roles (Migration 0025):** the pipeline group role (`cks_pipeline`) may `SELECT`/`INSERT` `season_releases` and the `season_release_*` projection tables and activates only through `activate_season_release()`; it cannot change `season_release_policies`. The web group role (`cks_web`) has `SELECT` only. Rollback refuses any login whose role ends in `_pipeline` or `_web` (`src/cks_picks_cfb/season/release.py`).
- **Chart foundation (Migration 0026).** The `team_season_roster`, `team_game_stats` and `team_adjusted_epa` tables were introduced by `contracts/migrations/0026_team_chart_tables.sql` as the frozen `charts_v1` set. Migration 0026 remains a prerequisite for 0027. Retained `charts_v1` releases keep their recorded set and, when Charts publication is enabled, show release-backed success/PPA charts; `core_v1` releases show the unavailable-chart notice. Neither needs the yardage relation for readback or existing-chart queries. The pinned `teams` input must carry each team's `conference` (CFBD teams data). **New staging uses `charts_v2`, as described below.**
- **Yardage table (Migration 0027) and the `charts_v2` projection set.** Staging now requires the `charts_v2` set, which adds `team_game_yardage` (explosiveness counts), and refuses `core_v1` and `charts_v1` candidates. **Apply `contracts/migrations/0027_team_game_yardage.sql` to Preview, as the owner/migrator, before the first `charts_v2` staging there, and to Production before the first `charts_v2` staging there, even if the Charts UI is disabled.** Without it staging fails with `projection schema missing: team_game_yardage`. Prepare adds the `chart_yardage_recomputed` check, which recomputes the table from the pinned byplay input. Staging reads nothing new from storage: it checks the table's structure and requires that check's recorded evidence to match the candidate payload and the revision's pinned byplay SHA-256. `make season-release` passes the prepared revision manifest to staging for this. Retained `core_v1` and `charts_v1` releases stay readable, activatable and rollback-able with or without 0027, and the web app shows explosiveness only for a `charts_v2` release.
- **Object storage:** `CFB_ARTIFACT_ENV` selects the R2 credential set (`CFB_R2_PREVIEW_*` for `preview`, `CFB_R2_*` otherwise). Both sets currently name the same bucket, `cks-picks-cfb-preview`; immutable artifacts are checksummed and environment-neutral, and environment separation is by Neon branch. Any command run *without* a wrapper defaults to `CFB_ARTIFACT_ENV=production`, so every data command below runs under a wrapper.
- **Graphs (`/stats`):** published with no feature flag since the `dev` to `main` release of 2026-10-25; the former `CFB_CHARTS_ENABLED` gate was removed from the code. `/charts…` redirects to `/stats…`. Graphs reads the chart projection tables of the active release, so a release without them shows the unavailable state.
- **Vercel:** the [site](https://c-ks-picks-cfb.vercel.app) (Root Directory `web/`) deploys from `main` and reads Production through `cks_prod_web`. `dev` is the working branch.
- **Run locally against an environment:** `make web-local ENV=preview` (or `ENV=production`).

---

## Promotion and source-ingestion boundary

**Owner rule, 2026-10-19:** Moving an accepted release from Preview to Production must never query CFBD or another upstream provider. Promotion verifies the retained candidate, pinned inputs, independent Preview proof and Production readback. It does not capture new lines, refresh schedules, or re-ingest historical plays/game statistics. If code or schema compatibility requires a new candidate, rebuild it from the certified immutable inputs; do not equate recomputation with source re-ingestion. A source/market refresh is a separate weekly operation or explicitly scoped repair, not an implicit promotion prerequisite.

**Weekly-process boundary (implemented 2026-10-25):** the normal week close/open is `make season-close-week` (builder `--incremental`, controller command `advance-week`). It fetches only the season schedule refresh, the request inventory plus plays and game statistics for the completed week, and the market captures you run explicitly; certified earlier-week Bronze captures are carried into the Silver builds, and the completed-week schedule and finals are gated against the previous certified revision — any difference stops the run and names the affected games. The full-history path (`make season-revision`, behind `FULL_HISTORY=1`) re-ingests Weeks 0..N−1 and is reserved for explicitly approved history repairs until the budgeted repair mode is implemented. Promotion must never query a provider (unchanged). See [the process-review brief](../planning/weekly-operations-process-review.md) and the [2026-10-25 contract](../plans/2026-10-25/01-incremental-close-week-rollover.md).

The October 19 promotion mistakenly started the full-history path. It was stopped during Week 3; no partial refresh output was selected or activated. The successful release reused the certified football input hashes. Preserve the receipts as evidence; do not rerun the cancelled controller or silently broaden future provider requests.

## Automated weekly update

Since 2026-10-26 the weekly cadence below can run unattended in the GitHub Actions workflow `.github/workflows/weekly-season-update.yml`, driven by `scripts/ops/weekly_automation.py`. The controller runs the same commands as the `make season-*` targets (it mirrors the wrappers without `zsh` or the macOS Keychain, taking credentials from the job environment), in one job, because the run manifest stores absolute candidate paths and release re-hashes the candidate from local disk.

**Schedule (primary slots at 17:07 UTC, which is 13:07 ET in daylight time and 12:07 ET in standard time; backup slots at 22:37 UTC the same day):**

- Sunday: close the completed week and open the next (the full cadence below: capture, build, score exceptions, prepare, parity, Preview release, Production release, live health probe).
- Monday: market refresh for the active week. It runs when the active release has fewer than 100% of games lined, or when the active release holds placeholder kickoff times (midnight Eastern, the provider's "time not announced") and the provider now shows a real time for at least one of them, even if the week is fully lined. It skips when the first kickoff has passed, or when the week is fully lined and every placeholder is still unannounced. Without a schedule refresh it stops without releasing when coverage did not improve.
- Monday kickoff-time refresh: when announced times are the reason to run, the controller first runs `python -m cks_picks_cfb.ops refresh-schedule` (one CFBD request for the season schedule; rebuilds `games` and `game_outcomes` Silver and runs the completed-week stop gate), then captures lines as usual. `build_market_revision.py --schedule-ref` swaps the `schedule` and `venue_games` pins together. Game metadata may be corrected in any week, split by effect. Display-only fields (venue, venue id, attendance and similar) and kickoff time may differ in any week, completed weeks included. Model-relevant fields stop the run red for an owner decision, naming the game IDs, with nothing committed: a game added or cancelled, or a changed week, home or away team, or `neutral_site`. A completed-week kickoff change is reported (count and game IDs) and re-checked against the retained quotes and the manifest cutoffs: the build refuses, naming game IDs, if a corrected kickoff would change whether a quote was captured strictly before kickoff, a week's cutoff before its first kickoff, or the six-hour margin after earlier kickoffs. Limit: the re-check covers the retained market quotes, not the retrospective CFBD fallback lines. The new release must pass parity, where `start_date` of `games` rows and the display columns of `game_venues` rows may differ in every week only when the schedule pin changed (`check_release_parity.py --previous-manifest`); `neutral_site`, predictions, ratings and grades stay strict. A schedule refresh releases even when line coverage did not improve. The completed-week stop gate (`verify_completed_week_stability.py`) runs here with `--allow-metadata-corrections`, which ignores only `kickoff_utc`, `start_time_tbd`, `venue`, `venue_id`, `attendance`, `excitement_index`, `highlights` and `notes` of `games`, so a corrected kickoff or venue and a late-filled `attendance` or `excitement_index` no longer stop the Monday refresh; scores, teams, week, `neutral_site`, pregame Elo, the game set and all `game_outcomes` stay strict. The Sunday close gate does not pass the flag and is unchanged.
- Monday catch-up: if the active week has already kicked off, Sunday's close never rolled it over, so Monday runs the close-week path instead of a market refresh. It resumes at prepare when the manifest is already committed, completes the rollover, or fails red with the close-week stop reason (for example a game without a final score). It never ends as a green skip. `accept_cutoff_correction` is still owner-dispatched and applies only to this close-week path.
- Backup slots: GitHub `schedule` is best-effort, and runs are delayed by hours or dropped on GitHub's side. Each day therefore has a second slot (Sunday `37 22 * * 0`, Monday `37 22 * * 1`; Sunday `7 17 * * 0` and Monday `7 17 * * 1` remain the primary slots). The controller is idempotent, so a duplicate run after a successful close is a fast no-op skip ("already rolled over"). A backup slot that fires while a delayed run is still going queues behind it in the `weekly-season-update` concurrency group, then skips as "already rolled over". After an interrupted run, the next slot resumes at prepare.
- Manual fallback if every slot is missed: `gh workflow run weekly-season-update.yml --ref dev -f mode=close-week`.
- Where changes take effect: edits to the workflow file (crons, mode mapping) apply only after a `dev` to `main` release PR, because GitHub reads schedules from the default branch. Controller changes apply from `dev` immediately, since the job checks out `dev`.

**Gates (any failure stops the run before the next step; nothing further is activated):**

- Week detection reads the active Production release. It stops when the upcoming week's first kickoff has passed or when any completed-week game lacks a final score (a human is needed). After week 15 it runs the final close once (see [End of the regular season](#end-of-the-regular-season)) and then skips.
- The revision builder's stop gate (completed-week schedule and finals unchanged) and its check that completed-week cutoffs match the previous certified manifest.
- Score-reconciliation exceptions are added automatically only when the final score equals the sum of the quarter line scores for that team-game; otherwise the run stops and names the games. An earlier-week exception changing or becoming unused also stops the run.
- Prepare passes every `season_verification_v2` check.
- Parity against the active Preview release. When the candidate's revision manifest carries `historical_lines`, the gate also accepts, once and only for games `401871090`, `401871051` and `401871066`, the addition of their `cfbd_retrospective` quotes, snapshots, selections and grades with the matching `system_stats` movement; everything else is unchanged. For the close: completed-week predictions, variances, grades and earlier rating snapshots are identical within 1e-9. For the refresh: ratings, predictions, features and all grades are identical, and only the upcoming week's line, edge, lean and pending-pick columns differ. The upcoming week must be 100% predicted; line coverage is reported but does not block.
- Preview release with `--expected-previous-release-id` read from the database, then Production release with the independent Preview proof, then a probe of the live `/api/health` until it reports the new release.

**Commits.** The job commits the revision manifest and the exceptions file and pushes to `dev` before it prepares, then makes no further commit, except the empty retry commit pushed when Preview already holds the release id with different bytes (prepare needs a clean tree and release needs `HEAD` equal to the prepared commit). The push does not fetch or rebase: if `origin/dev` moved after checkout (a human push during the first minutes of a run), the push is rejected, the run stops red before prepare or release, and nothing is released; rerun it or let the backup slot complete it. Pushes made with `GITHUB_TOKEN` do not trigger `ci.yml`, so the workflow runs its own gates and does not rely on CI for that commit.

**Public output.** The repository is public, so logs and artifacts carry only IDs, hashes and counts. The uploaded receipt artifact holds small reports, the run manifest and a summary JSON.

**Resume.** If `conf/season/2026/revision_manifest_w<NEXT_WEEK>_v1.json` already exists on `dev`, the controller skips capture and build and resumes at prepare.

**Run it by hand.** In GitHub open Actions, choose "Weekly season update", then Run workflow, or use the CLI. Inputs:

- `mode`: `close-week`, `market-refresh` or `plan-only`. `plan-only` detects the week, checks that secrets and database roles are present and read-only, and computes cutoffs; it makes no provider call and no write.
- `force`: run even when the week gate would skip (for example a refresh with full line coverage).
- `skip_production`: stop after the Preview release, for a rehearsal.
- `accept_cutoff_correction`: `close-week` only, for one owner-chosen run. A completed week number whose pregame rating-snapshot `cutoff_utc` the parity gate may accept as changed; every value column of those rows still compares strictly. Leave it blank otherwise; the schedule never sets it. It was added for the Week 10 close (2026-11-01), whose manifest corrects the stale Week 8 cutoff that the Week 9 manifests carried.

```bash
gh workflow run weekly-season-update.yml -f mode=plan-only
gh workflow run weekly-season-update.yml -f mode=close-week -f skip_production=true
gh workflow run weekly-season-update.yml --ref dev -f mode=close-week -f accept_cutoff_correction=8
```

**Disable.** Set the repository variable `CFB_WEEKLY_AUTOMATION_ENABLED` to anything other than `true` (or delete it); scheduled runs are then skipped. A manual `workflow_dispatch` still runs, so rehearsals work before the schedule is enabled. In-flight runs are not cancelled, and the `weekly-season-update` concurrency group queues overlapping runs.

```bash
gh variable set CFB_WEEKLY_AUTOMATION_ENABLED --body false
```

**Roll back.** Automation never rolls back. Disable it first, then follow the owner-only [Rollback Procedure](#rollback-procedure) to reactivate the prior verified release. Preview rollback is not supported; release a new candidate instead.

**Owner one-time setup.**

1. In the repository settings create the GitHub environment `season-production`. Set its deployment branch policy to selected branches `main` and `dev` (scheduled runs evaluate against `refs/heads/main`; manual runs on `dev` need `dev`).
2. Add the Production pipeline credential to that environment, piping from the Keychain so it never reaches shell history:
   ```bash
   security find-generic-password -s 'ckspicks-cfb/production/pipeline-url' -a cks_prod_pipeline -w | gh secret set PRODUCTION_PIPELINE_DATABASE_URL --env season-production
   ```
3. Add the Odds API key to the same environment from the local `.env`:
   ```bash
   grep '^THE_ODDS_API_KEY=' .env | cut -d= -f2- | gh secret set THE_ODDS_API_KEY --env season-production
   ```
4. Confirm the repository-level secrets also used by the pregame capture workflow exist: `CFBD_API_KEY`, `CFB_R2_PREVIEW_*`. The repo-level `PREVIEW_DATABASE_URL` logs in as the Neon owner, which V5 releases refuse, so the workflow instead reads the `season-production` environment secret `PREVIEW_PIPELINE_DATABASE_URL` (the `cks_preview_pipeline` login):

   ```bash
   security find-generic-password -s 'ckspicks-cfb/preview-2026/pipeline-url' -a cks_preview_pipeline -w | gh secret set PREVIEW_PIPELINE_DATABASE_URL --env season-production
   ```
5. Release `dev` to `main` (merge commit; see Step 4) so the schedule is active, then run `plan-only` and a `close-week` rehearsal with `skip_production=true`.
6. Set `CFB_WEEKLY_AUTOMATION_ENABLED=true` only after the rehearsal passes:
   ```bash
   gh variable set CFB_WEEKLY_AUTOMATION_ENABLED --body true
   ```

### Noon Eastern dispatcher

GitHub `schedule` runs for `weekly-season-update.yml` arrive 3 to 7 hours late, so a Cloudflare Worker in `ops/noon-dispatch` calls the `workflow_dispatch` API at 12:00 America/New_York: Sundays with `mode=close-week`, Mondays with `mode=market-refresh`. It never sends `force`, `skip_production` or `accept_cutoff_correction`. Setup and tests are in `ops/noon-dispatch/README.md`.

- **Kill switch.** `CFB_WEEKLY_AUTOMATION_ENABLED` now gates both the GitHub schedule and the Worker. Before dispatching, the Worker reads the variable and skips unless it is exactly `true`; a missing variable, a failed read or any other value means no dispatch.
- **Manual runs.** A manual `workflow_dispatch` from the Actions page (or `gh workflow run`) still bypasses the variable, as before.
- **Backup.** The GitHub cron slots stay in the workflow as backup. The controller is idempotent, so a late scheduled run after a successful Worker dispatch skips.
- **Token renewal.** The Worker uses a fine-grained token (single repository, "Actions: Read and write" and "Variables: Read") stored as the Worker secret `GITHUB_TOKEN`. Before it expires, create a new token and run `npx wrangler secret put GITHUB_TOKEN` from `ops/noon-dispatch`; no redeploy is needed. An expired token shows as a 401 in the Cloudflare logs.
- **Disable.** Set `CFB_WEEKLY_AUTOMATION_ENABLED` to `false` (this stops both the schedule and the Worker), or delete the Worker's cron triggers in the Cloudflare dashboard, or run `npx wrangler delete` from `ops/noon-dispatch`.

### End of the regular season

The official 2026 record ends with the last regular-season week, **week 15** (Army-Navy, Saturday 2026-12-12; verified 2026-11-11 against the provider schedule, which files no regular-season game in week 14 or 16). The week-14 close opens week 15 exactly as every earlier close does. The Sunday 2026-12-13 run then performs the **final close**:

- **What runs.** Detection sees active week 15 with every week-15 game final and no week 16, and decides `run` with the final flag. The controller captures only the week-15 lines (no week-16 lines or odds quotes exist), builds `conf/season/2026/revision_manifest_w16_v1.json` (the "week 16" name is the builder's week-to-forecast convention; its `pre_week_cutoffs["16"]` only fixes the run's as-of and nothing forecasts week 16), prepares with `--through-week 15` and no `--next-week`, checks parity with `--completed-week 15 --upcoming-week 15` (the final week stays the 100%-predicted week; weeks 0..14 compare strictly), then releases to Preview and Production. The release carries every week through 15 graded, `active_week` equal to 15 and no next slate.
- **Every gate still applies.** Verification (`season_verification_v2`), parity, Preview before Production, the expected-previous-release check and the live health probe are unchanged; the health probe expects week 15.
- **After it.** Later scheduled runs (Sunday backup, Monday, every following week) detect that the active release's revision manifest is the committed week-16 manifest and skip green with "the final regular-season close (week 15) is already live". A run never fails and never opens a postseason week. If a week-16 regular game ever appears in the provider schedule, the run skips with "past the final regular-season week" instead of closing, and `FINAL_REGULAR_WEEK` needs a decision.
- **Owner checks after the close.** `/api/health` reports the final release at week 15 with no later slate; the Model page record includes week 15; the home page shows "Regular season complete" with the final record; the next scheduled run skips with the reason above. If the Sunday run is late or missing, dispatch `close-week` (the Monday run also completes it as a catch-up).
- **Postseason coverage.** The weekly regular-season workflow ends here. The [CFP coverage contract](../plans/2026-12-20/cfp-coverage.md) authorizes a separate manually refreshed 2026 playoff slate and record; other bowls are excluded. Full postseason modeling remains an offseason item ([backlog](../planning/offseason-2027-backlog.md)).

### Refresh the 2026 CFP slate

The first-round results and quarterfinal forecasts use a small, separate public projection. As teams advance, update `conf/season/2026/cfp_bracket.json` with confirmed team pairs and UTC kickoffs from the [official CFP schedule](https://collegefootballplayoff.com/sports/football/schedule/2026-27), retain previous slots, and add official final scores to completed games. Refresh before kickoff and again after final results are available. The scheduled regular-season workflow remains closed.

From the repository root, confirm the R2 backend and Preview credentials, then run:

```bash
CFB_ARTIFACT_ENV=preview PYTHONPATH=src:. uv run python scripts/pipeline/publish_cfp.py --env-file .env refresh --output web/src/data/cfp-2026.json
PYTHONPATH=src:. uv run python scripts/pipeline/publish_cfp.py validate --projection web/src/data/cfp-2026.json
```

The live refresh captures the CFBD schedule and Odds API board into immutable R2 evidence under `lake/cfp/season=2026/`, and writes a hash-pinned projection after readback. If preparation fails after capture, repeat only `prepare` with the printed `--capture-uri` and `--capture-sha256` and the same `--output`. `--no-odds` skips the paid board request when settling results; previously captured lines are carried forward. The forecast model and final regular-season inputs are pinned by the model and EPA revision manifests. Playoff market comparisons use the latest eligible snapshot's consensus or provider median, with no retrospective fallback. Inspect the projected games and grades against the official bracket before committing the JSON and releasing the web app through the normal Preview and owner-approved Production workflow.

- **Before it runs.** The controller runs from `dev`, and the workflow file is unchanged. The web notice reaches the public site with a `dev` to `main` release, which must land before the week-15 games finish. A `plan-only` dispatch after that release confirms detection with no provider call or write.

Everything below is the manual procedure the automation mirrors; use it when the automation is disabled or stops.

---

## Weekly Cadence (Step-by-Step)

Placeholders: `<COMPLETED_WEEK>` is the week whose finals are in; `<NEXT_WEEK>` is `<COMPLETED_WEEK> + 1`, the week being forecast. Each `make season-*` target wraps the command shown next to it; `WEEK` in those targets is always `<NEXT_WEEK>`.

> **Clean tree, one commit.** `run_season.py prepare` refuses a dirty working tree, and `release` refuses unless `HEAD` is the exact commit the candidate was prepared from. Commit the revision manifest *before* prepare, and **do not commit anything between prepare and the last release** (Preview and Production). Session logs and `docs/status.md` updates wait until Step 4. Ignored outputs under `artifacts/season/` do not dirty the tree.

### 1. Capture Lines, Build the Revision, Prepare the Candidate

Run this after every completed-week game is final and before the first upcoming-week kickoff.

**1a. Choose the two cutoffs.** Both are UTC ISO-8601 timestamps that become part of the revision manifest:

- `POST_WEEK_CUTOFF`: the post-week cutoff of `<COMPLETED_WEEK>`, after its last game has finished and finals are posted. It is passed as the builder's `--as-of` (Silver as-of). Example: Week 6's was `2026-10-11T15:00:00Z` (Sunday morning), used to build the Week 7 manifest.
- `PRE_WEEK_CUTOFF`: the pre-week cutoff of `<NEXT_WEEK>`. It must be later than every line capture in 1b that should count, at least 6 hours after every earlier-week kickoff, and **strictly before the first `<NEXT_WEEK>` kickoff** (`season/prepare.py` refuses otherwise). Example: Week 7's was `2026-10-13T18:00:00Z`; Week 8's first kickoff is Tuesday `2026-10-20T23:00:00Z`, so `2026-10-20T18:00:00Z` works.

```bash
POST_WEEK_CUTOFF="<YYYY-MM-DDTHH:MM:SSZ>"
PRE_WEEK_CUTOFF="<YYYY-MM-DDTHH:MM:SSZ>"
RUN_ID="w<NEXT_WEEK>-revision-$(date -u +%Y%m%d%H%M)"   # fresh for every real build
```

**1b. Capture lines.** The builder includes every registered 2026 CFBD `betting_lines` and Odds API capture registered *before the builder runs*, so capture first. Run under the Preview wrapper:

```bash
# Completed-week CFBD lines (closing lines) and upcoming-week CFBD lines
CFB_STORAGE_BACKEND=r2 PYTHONPATH=.:src zsh scripts/ops/with_preview_env.sh \
  uv run python scripts/data/ingest_week.py --year 2026 --week <COMPLETED_WEEK> --entities betting_lines
CFB_STORAGE_BACKEND=r2 PYTHONPATH=.:src zsh scripts/ops/with_preview_env.sh \
  uv run python scripts/data/ingest_week.py --year 2026 --week <NEXT_WEEK> --entities betting_lines

# Upcoming-week Odds API quotes (paid: one request, ~2 credits; omit --confirm for the estimate only)
CFB_STORAGE_BACKEND=r2 PYTHONPATH=.:src zsh scripts/ops/with_preview_env.sh \
  uv run python scripts/data/fetch_odds_api_market_quotes.py --year 2026 --week <NEXT_WEEK> --confirm
```

The Odds API script must run under the wrapper. Without it, storage falls back to the Production credential set and the capture is registered through whatever `DATABASE_URL` is in `.env`. Betting lines alone need no `--request-inventory`.

Do not run `ingest_season.py --entities games`, `build_expected_request_inventory.py` or `ingest_week.py --entities plays` by hand. The builder's controller run does the schedule refresh plus the completed week's inventory, plays and game statistics (incremental path, 1c) — or all weeks 0 to `<COMPLETED_WEEK>` on the full-history repair path.

**1c. Build the revision incrementally — the normal weekly path.** `make season-close-week WEEK=<NEXT_WEEK> …` runs `build_season_revision.py --incremental`, which:

1. Picks the previous manifest — by default the highest-versioned `conf/season/2026/revision_manifest_w<COMPLETED_WEEK>_v<k>.json` (the builder prints which file and why; override with `PREVIOUS_MANIFEST=<path>`) — and resolves the certified carry set from it: the `byplay` manifest's parent version IDs resolve to the certified `plays` and `team_game_stats` versions, whose `source_capture_ids` are the retained Bronze captures.
2. Runs the controller's `advance-week` steps: the season schedule refresh, then `request_inventory_week_<COMPLETED_WEEK>`, `ingest_plays_week_<COMPLETED_WEEK>` and `ingest_game_stats_week_<COMPLETED_WEEK>` — the completed week only.
3. Builds Silver `games` and `game_outcomes` from the fresh capture, runs the stop gate (`verify_completed_week_stability`: completed weeks 0..N−2 must equal the previous certified schedule and finals; any difference stops the run and names the games — route them to an approved repair, never a silent rewrite), then builds `plays` and `team_game_stats` from the union of the carried captures and the new week's captures.
4. Derives `byplay`, `drives` and `source_reconciliation` from that Silver, builds one content-addressed cumulative `market_quotes` version from every registered capture, and writes `conf/season/2026/revision_manifest_w<NEXT_WEEK>_v1.json`.

`venues`, `teams`, `score_reconciliation_exceptions` and, when the previous manifest pins it, `historical_lines` (the CFBD retrospective lines for three Week 6 games) are copied unchanged from the previous manifest.

```bash
make season-close-week WEEK=<NEXT_WEEK> AS_OF="$POST_WEEK_CUTOFF" \
  PRE_WEEK_CUTOFF="$PRE_WEEK_CUTOFF" RUN_ID="$RUN_ID"
# = CFB_STORAGE_BACKEND=r2 PYTHONPATH=src:. zsh scripts/ops/with_preview_env.sh \
#     uv run python scripts/pipeline/build_season_revision.py \
#       --season 2026 --week <NEXT_WEEK> --environment preview --incremental \
#       --as-of "$POST_WEEK_CUTOFF" --pre-week-cutoff "$PRE_WEEK_CUTOFF" \
#       --pipeline-run-id "$RUN_ID"
```

- **It refuses to overwrite** an existing `revision_manifest_w<NEXT_WEEK>_v1.json`. Delete any stale or template file for that week first.
- **`DRY=1` (`--dry-run`) re-checks an existing run; it cannot preview a new one.** It fetches nothing and reads the Silver refs that `RUN_ID` already wrote under `artifacts/preview/pipeline-runs/<RUN_ID>/`, so it fails for a run ID that has not completed. It builds the derived and market versions in a temporary directory and prints the manifest. It uploads, registers and writes nothing, and ignores the overwrite rule.
- **Dry-run does not evaluate the stop gate.** The builder prints an explicit `Stop gate NOT evaluated in dry-run` line; a dry run is not evidence that completed-week history is unchanged.
- **Stop gate:** if the gate reports a changed completed-week game, stop. The affected history needs an explicitly approved repair; do not delete the manifest and retry silently.

Check that every completed FBS game has a score, the required play/drive streams and reconciled totals. The `source_reconciliation` build fails on blocking conflicts.

#### History repair (full-history path; not the weekly rollover)

`make season-revision FULL_HISTORY=1 …` runs the same builder without `--incremental`: the controller's `prepare-week` steps re-ingest the raw schedule and, for **every** completed week 0 to N−1, the request inventory, `plays` and `game_stats`, before rebuilding all Silver. This re-queries already-certified history and must only run with an explicit owner-approved repair scope identifying the affected weeks, games and reason. A budgeted, scoped repair mode remains deferred to the [incremental-ingestion contract](../plans/2026-10-20/02-incremental-weekly-ingestion.md).

**1d. Refresh the score-reconciliation exceptions.** Prepare requires exact per-team-game score reconciliation. `conf/season/2026/score_reconciliation_exceptions.json` lists the only allowed mismatches as `game_id`, `team` and `reason`. An unlisted mismatch fails, and so does an **unused** exception, for example a game whose play-by-play was repaired. The manifest pins the file by SHA-256 under `score_reconciliation_exceptions`, and prepare fails with `input checksum changed` if the file differs. The builder only copies the previous manifest's entry, and the Week 7 manifest has none. So after each week's finals:

> **Known limitation (owner-accepted 2026-10-25).** The file is edited in place each week, so only the newest revision's pin matches it. An earlier revision (Week 7 and the Week 8 revisions `w8_v1` to `w8_v3`) can no longer be re-prepared from its manifest: prepare fails with `input checksum changed`. Releases already prepared and activated are stored and unaffected, and rollback reuses the stored release without re-reading the manifest. A mismatch here means the play-by-play feed is incomplete for a team-game (for example Ole Miss at Texas, Week 8: the feed summed to 3 of 27 points); the final score is correct, and the model marks the affected sides' scoring measurements missing instead of using the partial total. Keeping a per-revision exceptions file would remove the limitation and needs builder support; it is not implemented.

1. Edit the file to list exactly the team-games that do not reconcile through `<COMPLETED_WEEK>`. Add the new week's mismatches and remove any repaired game.
2. Pin it in the new manifest:
   ```bash
   uv run python -c "import hashlib, json, pathlib, sys; m = pathlib.Path(sys.argv[1]); e = 'conf/season/2026/score_reconciliation_exceptions.json'; d = json.loads(m.read_text()); d['score_reconciliation_exceptions'] = {'uri': e, 'sha256': hashlib.sha256(pathlib.Path(e).read_bytes()).hexdigest()}; m.write_text(json.dumps(d, indent=2) + '\n')" \
     conf/season/2026/revision_manifest_w<NEXT_WEEK>_v1.json
   ```
   Prepare's failure lists `score reconciliation differs: game G, team T` (add it) and `unused score reconciliation exception: game G, team T` (remove it). If prepare fails on either, edit the file, repeat this step, commit, and rerun prepare.

**1e. Commit.** Review the manifest, then commit it with the exceptions file so the tree is clean:

```bash
git add conf/season/2026/revision_manifest_w<NEXT_WEEK>_v1.json conf/season/2026/score_reconciliation_exceptions.json
git commit -m "chore(season): add Week <NEXT_WEEK> revision manifest"
git status --porcelain   # must print nothing
```

**1f. Prepare from the clean tree.** Use `PRE_WEEK_CUTOFF` as the run's `--as-of`. For the live upcoming week, the forecast cutoff is the run's `--as-of`. When that week is later reconstructed, its cutoff is the pinned `PRE_WEEK_CUTOFF`. Setting both to the same value makes the published forecast and the later reconstruction agree. `--as-of` cannot be in the future, so run prepare at or after `PRE_WEEK_CUTOFF` and before the first `<NEXT_WEEK>` kickoff:

```bash
make season-prepare WEEK=<NEXT_WEEK> AS_OF="$PRE_WEEK_CUTOFF"   # add MANIFEST=<path> for a later revision of the week
# = CFB_STORAGE_BACKEND=r2 PYTHONPATH=src:. zsh scripts/ops/with_preview_env.sh \
#     uv run python scripts/pipeline/run_season.py prepare \
#       --model-manifest conf/season/2026/model_manifest_v1.json \
#       --revision-manifest conf/season/2026/revision_manifest_w<NEXT_WEEK>_v1.json \
#       --through-week <COMPLETED_WEEK> --next-week <NEXT_WEEK> \
#       --as-of "$PRE_WEEK_CUTOFF" --output artifacts/season/2026/preview --environment preview
```

`--reconstruct-next-week` (`RECONSTRUCT=1`) is **not** part of the normal weekly run. Pass it only to reconstruct the upcoming week *after* its pre-week cutoff, for example once games have kicked off. It forecasts the full slate at the pinned `PRE_WEEK_CUTOFF` instead of `--as-of`; `--as-of` may then be the current time.

The runner will:
- Recompute measurements, ratings, predictions, and grades.
- Execute the full versioned verification suite (32 checks for `resume_v1`).
- Output the candidate artifact under `artifacts/season/2026/preview/<RELEASE_ID>/`.
- Print the candidate manifest including `release_id` and the `serving_projections` SHA-256.

Read both values back from the retained output:

```bash
uv run python scripts/pipeline/run_season.py status --output artifacts/season/2026/preview
uv run python -c "import json, sys; m = json.load(open(sys.argv[1])); print(m['release_id'], m['output_refs']['serving_projections']['sha256'])" \
  artifacts/season/2026/preview/<RELEASE_ID>/run-manifest.json
```

> **Two forms of the release ID.** The local folder and run manifest use the bare ID (`season-2026-...`). The database stores it prefixed with the environment (`preview-season-2026-...`, `production-season-2026-...`). `run_season.py release`/`rollback` accept either form for `--release-id` and `--expected-previous-release-id`, prepend the environment to a bare ID, and reject an ID prefixed with the other environment. `make season-release RELEASE_ID=` also accepts either form.

---

### Mid-week line refresh

Use this to refresh the upcoming week's spreads and totals before kickoff without touching football inputs. It is market-only: every certified football input, completed-week cutoff and score exception stays byte-identical, and only the cumulative `market_quotes` version, the upcoming week's pre-week cutoff and the revision identity change.

1. **Capture the upcoming week only (paid; needs owner go-ahead).** Under `scripts/ops/with_preview_env.sh`:
   ```bash
   uv run python scripts/data/ingest_week.py --year 2026 --week <NEXT_WEEK> --entities betting_lines
   uv run python scripts/data/fetch_odds_api_market_quotes.py --year 2026 --week <NEXT_WEEK> --confirm   # ~2 credits
   ```
   Pass `--entities betting_lines`: the default is `plays,betting_lines`. No schedule, plays or historical weeks are fetched by this manual path (the automated Monday run may add the schedule refresh below). Note the time of the last capture.
2. **Build the revision.** Set `CUTOFF` to the last capture plus about five minutes. The builder reads stored captures (it never queries a provider), refuses to overwrite its target and registers the new quotes version:
   ```bash
   make season-market-revision WEEK=<NEXT_WEEK> FROM=conf/season/2026/revision_manifest_w<NEXT_WEEK>_v<N>.json \
     TO=conf/season/2026/revision_manifest_w<NEXT_WEEK>_v<N+1>.json \
     REVISION_ID=season-2026-w<NEXT_WEEK>-preview-r<N+1> CUTOFF=<ISO-8601 UTC>
   # = ... uv run python -m scripts.pipeline.build_market_revision --from-manifest ... --to-manifest ... \
   #       --revision-id ... --cutoff ... --target-week <NEXT_WEEK>
   ```
   Run it as a module; invoking the file directly fails with `No module named 'scripts'`. Check 100% spread and total coverage for the upcoming week in the new quotes.
3. **Commit the manifest** with `git add` of that one path, so the tree is clean.
4. **Wait until the clock passes `CUTOFF`**; prepare rejects a future `--as-of`. Then prepare with the new manifest:
   ```bash
   make season-prepare WEEK=<NEXT_WEEK> AS_OF=<CUTOFF> MANIFEST=conf/season/2026/revision_manifest_w<NEXT_WEEK>_v<N+1>.json
   ```
   All verification checks must pass. Do not commit again until the Production release is done: the candidate pins the exact code commit.
5. **Release to Preview, check parity, then Production** exactly as in sections 2 and 3, with `EXPECTED_PREVIOUS` set to the active release. Parity against the previous release should show identical predictions, variances, ratings and completed-week grades; only upcoming-week lines and leans may differ.

If other work sits uncommitted in your checkout (`prepare` and `release` reject any dirty tree, untracked files included), run prepare and release from a clean `git worktree` pinned to the manifest commit.

---

### Near-kickoff capture (analysis only)

Closing lines exist only while games are being played, so the official record has none ([record methodology](../modeling/record_methodology.md)). From Week 12 to Week 15 a separate capture stores the Odds API board shortly before kickoff, so closing-line value (does the line move toward the model between the early-week capture and kickoff?) can be studied later. Contract: [near-kickoff line capture](../plans/2026-11-12/01-near-kickoff-line-capture.md).

- **Separate by design.** The capture registers under Bronze entity `market_quotes_near_kickoff` (provider `the_odds_api`), not `market_quotes`. The revision builders, `season/inputs.py`, `prepare`, `market_snapshots`, `prediction_grades`, the record and the site never select that entity, so nothing in these captures can replace an early-week line. Step 1b and the mid-week refresh above are unchanged. Never pass a near-kickoff capture id to `build_week_market_snapshot.py --capture-id`; it refuses it.
- **Scheduler.** `.github/workflows/near-kickoff-capture.yml` (Preview credentials only; concurrency group `near-kickoff-capture`, distinct from the weekly update). Slots, in Eastern time: Saturday 09:00 primary and 10:15 backup; Tuesday to Friday 12:00 primary and 13:15 backup. Sunday and Monday are never scheduled. `scripts/ops/near_kickoff_slot.py` reads the stored schedule and decides per Eastern day: skip outside Weeks 12 to 15, skip when no game kicks off that day, skip when the earliest kickoff has passed (a late capture is not near-kickoff), skip when the slot already has a succeeded capture (so the backup skips after a successful primary and runs after a failed one), and stop after two midweek slots per week. Budget: about 2 credits per capture, about 24 for Weeks 12 to 15 (ceiling 50). Never use the historical-snapshot mode.
- **Matched-games check.** After the board is matched to the stored schedule, the capture counts the games that kick off later on the same Eastern day (the slot's day, not yet started) and how many of them got quotes. If that share is below `MIN_MATCH_RATIO` (0.80, in `scripts/data/fetch_odds_api_market_quotes.py`) the script exits non-zero, naming the counts, the ratio and the threshold, so the GitHub run fails and emails the owner. No expected games (for example a manual capture on a day without kickoffs) never fails. **The capture is still registered** (it is immutable analysis-only evidence and the credits are spent), but its ingestion run is marked `failed` with category `MatchRatioBelowThreshold`, so the slot is not counted as done and the backup slot retries. Pass `--min-match-ratio 0` to disable the check for a manual early or week-ahead capture; a low match nine days before kickoff is expected because most of the week's games are not on the board yet. In near-kickoff mode the unmatched-events warning prints the count and at most 5 sample names instead of the full list; weekly mode output is unchanged.
- **Release gate.** GitHub runs scheduled workflows only from `main`. After the `dev` to `main` release, the owner enables the capture by setting the repository variable: `gh variable set CFB_NEAR_KICKOFF_CAPTURE_ENABLED --body true`. Until then (and for any Saturday slate before the release) run the capture by hand, under the Preview wrapper, before the first kickoff:
  ```bash
  # Estimate only: prints the credit estimate, makes no provider request
  CFB_STORAGE_BACKEND=r2 PYTHONPATH=.:src zsh scripts/ops/with_preview_env.sh \
    uv run python scripts/data/fetch_odds_api_market_quotes.py --year 2026 --week <WEEK> --near-kickoff
  # Paid: one request, ~2 credits (needs owner go-ahead)
  CFB_STORAGE_BACKEND=r2 PYTHONPATH=.:src zsh scripts/ops/with_preview_env.sh \
    uv run python scripts/data/fetch_odds_api_market_quotes.py --year 2026 --week <WEEK> --near-kickoff --confirm
  ```
- **Check a capture.** `catalog.source_captures` shows `entity = 'market_quotes_near_kickoff'`, `captured_at` earlier than the day's earliest kickoff, and the capture id appears in no revision manifest and no `prediction_grades` row. A rerun produces a second immutable capture; it never overwrites.

---

### 2. Preview Release (Required Before Production)

Production release requires an independent read-only Preview rehearsal proof. Release in Preview first, from the same commit:

```bash
# Current active Preview release
zsh scripts/ops/with_preview_env.sh uv run python -c "
import os, psycopg
with psycopg.connect(os.environ['PREVIEW_DATABASE_URL']) as conn:
    print(conn.execute(\"SELECT release_id FROM season_releases WHERE environment = 'preview' AND status = 'active'\").fetchall())
"

# Stage and activate in Preview
make season-release ENV=preview RELEASE_ID=<RELEASE_ID> \
  PROJECTION_SHA=<PROJECTION_PAYLOAD_SHA256> EXPECTED_PREVIOUS=<ACTIVE_PREVIEW_RELEASE_ID>
# = CFB_STORAGE_BACKEND=r2 PYTHONPATH=src:. zsh scripts/ops/with_preview_env.sh \
#     uv run python scripts/pipeline/run_season.py release --environment preview \
#       --expected-previous-release-id <ACTIVE_PREVIEW_RELEASE_ID> \
#       --run-manifest artifacts/season/2026/preview/<RELEASE_ID>/run-manifest.json \
#       --projection-payload-sha256 <PROJECTION_PAYLOAD_SHA256>
```

Verify the local web app on Preview (`make web-local ENV=preview`, then `http://localhost:3000`):
- `/` (Games): Active week picks displayed with correct model margins and edges; completed weeks show scored results under the same week view (phase chip).
- `/ratings`: Team ratings ranked accurately.
- `/model`: Cumulative ATS record matches database grades.
- `/model/method`: Method page loads; `#elite-reference` anchor resolves.

---

### EPA candidate parity (post-close)

Before releasing a `resume_v2` EPA candidate to Preview, while the PPA final close is still active, compare the two. Migration `0030` must already be applied. See the [adoption contract](../plans/2026-12-09/cfbfastr-epa-adoption.md).

```bash
DATABASE_URL=<preview url> uv run python -m scripts.pipeline.check_epa_parity \
  --candidate-dir artifacts/season/2026/epa-candidate/<run id> --report <path>.json
```

Once an EPA candidate is the active Preview release, a later candidate is still compared with the PPA final close: add `--base-release-id <PPA release id>`. That release is read whatever its status, and must have been built from the manifest named in the candidate's `derived_from`.

#### Preview sequence: stage, check storage, then activate

Preview has no rollback, so the storage limits are checked while the candidate is staged and the PPA release is still active. Run the steps in order, from the commit that prepared the candidate. `<EPA id>` is `preview-<run id>`; `<PPA id>` is the active final-close release.

Branch size means Neon's **logical size**: `logical_size` (bytes; 1 MB = 1048576) from the Neon console or API, project `red-cloud-34959964`. Record each reading with its `updated_at`. `pg_database_size` is recorded beside it as a diagnostic and never decides a gate.

1. **Baseline, before the first staging attempt.** Record `<EPA id>`, `<PPA id>`, the logical size of the Preview branch (`br-noisy-cell-at4kpmbc`) with its `updated_at`, and `pg_database_size` in `artifacts/season/2026/epa-candidate/storage-baseline.json`:
   ```bash
   zsh scripts/ops/with_preview_env.sh zsh -c 'psql "$PREVIEW_DATABASE_URL" -At \
     -c "SELECT release_id FROM season_releases WHERE environment = '\''preview'\'' AND season = 2026 AND status = '\''active'\''" \
     -c "SELECT pg_database_size(current_database())" \
     -c "SELECT status FROM season_releases WHERE release_id = '\''<EPA id>'\''"'
   ```
   The last query prints nothing before the first staging attempt. If it prints a status, reuse the recorded baseline. If that file is missing, stop before activation: staging again adds no bytes, so a new measurement would hide the first call's cost. Never overwrite the file.
2. **Final-close row footprint, before staging.** Save the query below as `artifacts/season/2026/epa-candidate/release-footprint.sql` and run it for `<PPA id>`. Running it now finds a Neon query failure (such as missing XML support) while the original baseline is still usable:
   ```sql
   WITH per_table AS (
       SELECT c.relname AS table_name,
              query_to_xml(format(
                  'SELECT count(*) AS n, coalesce(sum(pg_column_size(t.*)), 0) AS b FROM public.%I t WHERE release_id = %L',
                  c.relname, :'release_id'), false, true, '') AS result
       FROM pg_class c
       JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'release_id' AND NOT a.attisdropped
       WHERE c.relnamespace = 'public'::regnamespace
         AND c.relkind = 'r'
         AND c.relname LIKE 'season\_release%'
   ), sized AS (
       SELECT table_name,
              (xpath('/row/n/text()', result))[1]::text::bigint AS row_count,
              (xpath('/row/b/text()', result))[1]::text::bigint AS bytes
       FROM per_table
   )
   SELECT coalesce(table_name, 'TOTAL') AS table_name,
          sum(row_count) AS row_count,
          sum(bytes) AS bytes
   FROM sized
   GROUP BY ROLLUP (table_name)
   ORDER BY grouping(table_name), table_name;
   ```
   ```bash
   zsh scripts/ops/with_preview_env.sh zsh -c 'psql "$PREVIEW_DATABASE_URL" -v release_id=<PPA id> \
     -f artifacts/season/2026/epa-candidate/release-footprint.sql'
   ```
3. **Stage only.** This commits the candidate and leaves `<PPA id>` active. `STAGE_ONLY=1` is refused for Production.
   ```bash
   make season-release ENV=preview STAGE_ONLY=1 SEASON_OUTPUT=artifacts/season/2026/epa-candidate \
     RELEASE_ID=<EPA id> PROJECTION_SHA=<PROJECTION_PAYLOAD_SHA256> EXPECTED_PREVIOUS=<PPA id>
   ```
4. **Measure again.**
   - Preview: read the logical size again, and repeat the `pg_database_size` query from step 1. The staging delta is this logical size minus the baseline recorded before the **first** staging attempt, including on retries. Neon's value can lag the database by 30 minutes or more, even while `updated_at` advances; a value that does not yet show the staged rows is not a measurement.
   - Production: read the current logical size of `br-winter-forest-atfe6qal`.
   - Run the footprint query for `<EPA id>`. The footprint is the `TOTAL` row's bytes: row data only, without indexes or page overhead, so it is not the database growth.
5. **Apply both gates.**
   - **Branch capacity (historical EPA adoption gate under the former Free plan):** Preview's measured post-stage logical size < 716.8 MB (70% of 1024 MB, strict), and Production's measured current logical size + the Preview staging delta < 716.8 MB.
   - **Release footprint:** the `<EPA id>` `TOTAL` bytes ≤ 1.10 × the `<PPA id>` `TOTAL` bytes, from the same release-scoped query.

   If either gate fails, stop. If a required Neon branch measurement is unavailable or the footprint query fails, pause before activation and report which measurement is missing. In both cases the PPA release stays active. Record the measurements in the session log and the adoption contract.
6. **Activate.** While `<PPA id>` is still active, capture `pre.json` ([adoption contract](../plans/2026-12-09/cfbfastr-epa-adoption.md), Increment 10 step 4). Then run the step 3 command without `STAGE_ONLY=1`: it stages the identical candidate again, returns the same ID and activates it only if `<PPA id>` is still active. Capture `post.json` and run `compare` with `--successor <EPA id>`.

---

### 3. Production Release

Once the Preview release is verified, still with no new commits:

```bash
# Current active Production release (read-only, pipeline role)
zsh scripts/ops/with_production_pipeline_env.sh uv run python -c "
import os, psycopg
with psycopg.connect(os.environ['DATABASE_URL']) as conn:
    print(conn.execute(\"SELECT release_id FROM season_releases WHERE environment = 'production' AND status = 'active'\").fetchall())
"

# Activate in Production: the Preview wrapper supplies the read-only Preview proof
# connection (PREVIEW_DATABASE_URL); the Production pipeline wrapper then sets
# DATABASE_URL and CFB_ARTIFACT_ENV=production.
make season-release ENV=production RELEASE_ID=<RELEASE_ID> \
  PROJECTION_SHA=<PROJECTION_PAYLOAD_SHA256> EXPECTED_PREVIOUS=<ACTIVE_PRODUCTION_RELEASE_ID>
# = CFB_STORAGE_BACKEND=r2 PYTHONPATH=src:. zsh scripts/ops/with_preview_env.sh \
#     zsh scripts/ops/with_production_pipeline_env.sh \
#     uv run python scripts/pipeline/run_season.py release --environment production \
#       --expected-previous-release-id <ACTIVE_PRODUCTION_RELEASE_ID> \
#       --run-manifest artifacts/season/2026/preview/<RELEASE_ID>/run-manifest.json \
#       --projection-payload-sha256 <PROJECTION_PAYLOAD_SHA256>
```

Production activation is automatic when the [automated weekly update](#automated-weekly-update) passes every gate (owner decision, 2026-10-26; [decision log](../decisions/decision_log.md)). A manual Production release follows the commands above and needs the Preview proof; **rollback stays owner-only** (see [Rollback Procedure](#rollback-procedure)).

---

### 4. Deployment and Verification

Commits are allowed again from here.

1. Release `dev` to `main` through a pull request merged with a **merge commit**, not a squash and not a fast-forward. `main` no longer fast-forwards from `dev` since the squash merge of PR #9, and another squash would diverge the branches again. The merge triggers the Vercel deployment:
   ```bash
   gh pr create --base main --head dev --title "chore(release): release dev to main"
   gh pr merge <PR_NUMBER> --merge
   ```

   GitHub enforces this: only merge commits are allowed on the repository, and `main` requires a pull request with the `Python tests` and `Web` checks passing, applied to admins too, with force-push and deletion blocked (`dev` blocks force-push and deletion only). Emergency valve, owner only: `gh api -X DELETE repos/connorkitchings/CKsPicks-CFB/branches/main/protection/enforce_admins`, make the change, then restore it with `gh api -X POST repos/connorkitchings/CKsPicks-CFB/branches/main/protection/enforce_admins`.
   Scheduled workflows run only from the default branch (`main`), so changes to `.github/workflows/weekly-season-update.yml` take effect only after this release.
2. Verify live production URLs:
   - `https://c-ks-picks-cfb.vercel.app/`
   - `https://c-ks-picks-cfb.vercel.app/ratings`
   - `https://c-ks-picks-cfb.vercel.app/model`
   - `https://c-ks-picks-cfb.vercel.app/stats` (expect 200)
   - `https://c-ks-picks-cfb.vercel.app/api/health`
3. Check the redirects below. Each returns 307 for now; switch to 308 only after owner acceptance (see the canonical-domain TODO). Query strings are preserved.
   - `/results?…` → `/?…`
   - `/matchup` → `/`
   - `/performance` → `/model`
   - `/methodology` → `/model/method`
   - `/charts…` → `/stats…` 

   Check one with: `curl -sI "https://c-ks-picks-cfb.vercel.app/results?probe=1" | grep -i -E "^(HTTP|location)"`
4. Update [`docs/status.md`](../status.md) with the active release ID, week state, and scoreboard.

**Optional cache warm-up.** The release data cache is keyed by deployment ID, so it is empty after each deploy. To warm it, request `/`, `/ratings` and `/model` once each. The active-release pointer refreshes within about 60 seconds of a new activation; the signed `/api/revalidate` endpoint makes the change visible immediately. The kill switch is `CFB_DATA_CACHE=0`, which bypasses the release-keyed cache.

**TODO:** confirm the canonical domain before the 307 → 308 switch. The live host is `c-ks-picks-cfb.vercel.app`, and `SITE_URL` in `web/src/lib/brand.ts` uses it (2026-10-25).

---

## Publishing Graphs (Charts)

Graphs (`/stats`, formerly Charts and Stats) was published on 2026-10-25 with no feature flag, so there is no publication or rollback procedure to run. Publication needs no data, release or pipeline change. If Graphs must be withdrawn, that is a code change on `dev` released to `main`. The flag-based procedure and its Preview rehearsal checklist are retained in the git history of this file.

## Rollback Procedure

If an activated Production release needs to be rolled back to a previous verified release. Rollback needs the owner/migrator login (the pipeline and web roles are refused), explicit owner approval and a decision reference, and a clean committed tree:

```bash
make season-rollback RELEASE_ID=<TARGET_PRIOR_RELEASE_ID> \
  EXPECTED_PREVIOUS=<CURRENT_ACTIVE_RELEASE_ID> \
  DECISION_REF="emergency-rollback-<reason>" OWNER_AUTHORIZED=1
# = CFB_STORAGE_BACKEND=r2 PYTHONPATH=src:. zsh scripts/ops/with_production_owner_env.sh \
#     uv run python scripts/pipeline/run_season.py rollback \
#       --environment production --season 2026 \
#       --release-id <TARGET_PRIOR_RELEASE_ID> \
#       --expected-previous-release-id <CURRENT_ACTIVE_RELEASE_ID> \
#       --owner-authorized --decision-ref "emergency-rollback-<reason>"
```

Both IDs may be bare (`season-2026-...`) or `production-`-prefixed. The rollback atomically reactivates the prior release's projections without deleting any data.

**Preview rollback is not supported by the tooling.** `run_season.py rollback --environment preview` connects through `PREVIEW_DATABASE_URL`. `with_preview_env.sh` sets that to the `cks_preview_pipeline` login, which `release.py` refuses for rollback. No wrapper or make target supplies a Preview owner login. The code accepts any login whose session and current role match, that holds `UPDATE` on `season_release_policies`, and whose role does not end in `_pipeline` or `_web`. A read-only check on 2026-10-16 showed that `cks_preview_migrator` holds that `UPDATE` grant (it is not a superuser), but no sanctioned wrapper or CLI path uses it for Preview, so it is not a supported recovery procedure. To change what Preview serves, prepare and release a new candidate instead.

### Owner credential

`scripts/ops/with_production_owner_env.sh` reads the Production owner/migrator URL from the macOS Keychain, exports `DATABASE_URL` and `CFB_ARTIFACT_ENV=production`, and never prints the URL. It exits non-zero if the item is missing or if the URL's login role ends in `_pipeline` or `_web`. The default item is service `ckspicks-cfb/production/owner-url`, account `cks_prod_owner`; override with `CFB_OWNER_KEYCHAIN_SERVICE` and `CFB_OWNER_KEYCHAIN_ACCOUNT`.

**Owner action (one time).** In macOS Keychain Access, create a password item with name `ckspicks-cfb/production/owner-url`, account `cks_prod_owner`, and the complete Production owner/migrator PostgreSQL URL as its password. The account is a Keychain label, not a required database role name. Copy the direct connection URL from the intended Production branch and existing owner/migrator role; do not reset shared credentials unless rotation is needed.

Avoid the interactive `security add-generic-password ... -w` prompt for database URLs: during the October 19 release it silently saved only 128 characters and truncated the final connection option. Do not put the URL directly in a shell command or chat. Use Keychain Access to preserve the complete value without shell-history or process-argument exposure.

Check that the item resolves (prints nothing secret; this checks availability and role shape, not database authentication):

```bash
zsh scripts/ops/with_production_owner_env.sh /usr/bin/true && echo "owner credential OK"
```
