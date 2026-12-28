# Project Context

## Product and current authority

Stratum CFB (repository `CKsPicks-CFB`) publishes college-football spread and total leans through a Next.js 16 / React 19 / Tailwind v4 web app. Python 3.12 produces V5 Blitzkrieg forecasts; Neon serves derived projections; Cloudflare R2 preserves immutable data and artifacts. See [`docs/status.md`](../docs/status.md) for live release IDs, week state and the scoreboard, the [V5 guide](../docs/modeling/v5_status.md) for the accepted model, and the [weekly runbook](../docs/ops/weekly_runbook.md) for all recurring operations.

V6 research sessions: follow the research restriction in [`AGENTS.md`](../AGENTS.md); do not open `docs/status.md`.

V5 is the only operational model. V4 lineage, windows and results are [historical evidence](../docs/modeling/v4_retrospective.md), no longer an operational rollback path. Rollback reactivates a prior verified V5 season release. Six slates are not a prelaunch gate; the cumulative 2026 record is monitoring evidence.

Strategic direction, execution order and next actions live in the [project roadmap](../docs/planning/project-roadmap.md); identify the workstream and advance its next deliverable before opening unrelated downstream work.

## Architecture

```text
CFBD / Odds API → immutable Bronze captures + catalog registry
→ reconciled Silver schedules, outcomes, plays, drives, market quotes
→ revision manifest with URIs, hashes, capture times and exact score exceptions
→ season engine: point-in-time measurements → ratings → forecasts → grades
→ verified serving projections → stage + atomic activate → Neon → Vercel
```

`build_season_revision.py` reuses controller ingestion/Silver steps and creates cumulative registered market inputs. `run_season.py prepare` reconstructs completed weeks and forecasts the next slate at its pre-week cutoff; `season_verification_v2` uses frozen checks per recorded projection set (24 for new `charts_v2` candidates). `run_season.py release` stages immutable projections and atomically activates the release after verification/readback, expected-prior-release checks and, for Production, independent Preview rehearsal proof. Active-release context makes the Games, Teams, Graphs and Model tabs and `/api/health` resolve the same release. Legacy web reads remain only as a fallback when there is no active season release.

Neon `season_releases`, `season_release_policies` and `season_release_*` projection tables are defined by migration `0025`; the latest migration is `0032` (restricted; the outcome query layer over the `history` game-ledger projection from `0031`; see [release archive and game history ledger](../docs/architecture/data_platform_2026.md#release-archive-and-game-history-ledger)). Earlier `prediction_runs`, `current_week`, `games`, grades and optional matchup tables remain for compatibility. Schema upgrades are append-only under `contracts/migrations/`; `contracts/schema.sql` and `schema.ts` are canonical. Web copies must pass `make contracts-check`.

## Operational invariants

- R2 is the durable source of truth; Neon is derived serving state and catalog metadata. `CFB_STORAGE_BACKEND=r2` selects the lake; `local` requires the external `CFB_MODEL_DATA_ROOT`. Never use repository-local `./data/`.
- Neon Launch has been active since the owner's upgrade on 2026-12-22. Plan long-term queryable history with paid storage economics; retain R2 as the durable archive and preserve verified-archive requirements before pruning. The [December 22 project review](../docs/planning/project-review-2026-12-22.md) compares architecture options and records the initial 2025/2026 website milestone. Its proposed technical changes require follow-on approval.
- Preview and Production use separate Neon branches and credentials. R2 credentials currently name the same immutable bucket; select the correct credential set with `CFB_ARTIFACT_ENV` through the environment wrappers. See the runbook's Environments section for roles and Keychain setup; never print secrets.
- Capture current lines before building the revision; reconcile the full FBS schedule against fresh spread and total coverage. Only registered captures enter cumulative market inputs. Registering additional captures can change best-quote grades and needs authorization.
- Exact per-team-game score reconciliation is mandatory, except for declared hash-pinned exceptions; unused exceptions fail too.
- Commit reviewed revision inputs before preparing from a clean tree. Do not commit between prepare and the last release: the code commit is part of candidate identity.
- Preview rehearsal precedes owner-approved Production activation. Production rollback requires owner authorization and the owner/migrator credential; the provided wrappers do not support Preview rollback.
- `make weekly`, `publish-week`, `freeze-week` and `close-week` refuse execution. Remaining legacy writers and the old ops publishing state machine are not the operational path.

## Modeling and evidence

V5 uses validated football measurements, primarily upstream opponent adjustment, continuous team ratings with changing prior/evidence credibility, and a rating-to-margin/total Ridge bridge. Market information never enters football features, ratings or model selection. Do not double-count schedule strength or rating variance. Polls/direct-core models are diagnostic-only; the original Phase 4B retained manifest is prohibited as a forecasting parent.

Research development windows are 2015–2019 and 2021–2025, excluding 2020 throughout. V4's sealed 2021–2025 chronology is historical and remains unchanged. Training and all target-aware transforms must precede prediction. Point-in-time data loading is mandatory for feature work.

The public 2026 record is one continuous V5 record from Week 0. Forecasts for started/reconstructed games use only pre-cutoff observations and remain visible on Games. Grading uses the best eligible pre-kickoff quote per game/target under the [record methodology](../docs/modeling/record_methodology.md). Pre-kickoff forecast freezes distinguish prospective provenance; historical point-in-time reconstruction does not become prospective evidence. Betting decisions are deferred; research stays isolated until separately promoted.

Maintain `season`, `week`, `game_id` and `team` keys, with consistent `off_*`, `def_*` and `adj_*` naming. See the [measurement catalog](../docs/modeling/measurement_catalog.md) and [rating requirements](../docs/modeling/rating_system_requirements.md).

## Code and tooling

| Concern | Location |
|---|---|
| Season preparation, grading, verification, serving and release | `src/cks_picks_cfb/season/` |
| Revision and season CLI | `scripts/pipeline/build_season_revision.py`, `run_season.py` |
| Pinned model and weekly revision contracts | `conf/season/2026/` |
| Lake, catalog, providers, Silver and reconciliation | `src/cks_picks_cfb/data/` |
| Football measurements | `src/cks_picks_cfb/features/` |
| Accepted V5 and isolated rating/forecast research | `src/cks_picks_cfb/ratings/`, `forecast/`, `ratings_lab/`, `audit/`; `scripts/research/` |
| Shared schema and migrations | `contracts/`, `src/cks_picks_cfb/db/` |
| Read-only release resolution and publication rendering | `web/src/lib/season-release-context.ts`, `queries.ts`, `publication.ts` |
| Keychain environment wrappers | `scripts/ops/` |

Python remains at the root; web owns its npm toolchain in `web/`. Use Make for pipeline work and `npm --prefix web run ...` for web work. V4 code was removed on 2026-10-22; V4 survives only as the [retrospective](../docs/modeling/v4_retrospective.md).

## Validation and workflow

### Model choice and subagents

Use these project preferences when the model is selectable. Follow the owner's instructions and applicable agent rules. Model choice grants no additional permissions.

| Work | Claude | Gemini in Antigravity |
|---|---|---|
| Documentation, focused tests, routine debugging | Sonnet | Neon Medium |
| Implementation against an approved contract, refactoring, repository audits | Sonnet | Neon High (default) |
| Complex migration design, concurrency, recovery, scientific judgment or independent review of high-risk changes | Opus | Carbon High |

**Before a complex migration, remind the owner to switch Gemini to Carbon High** or use Claude Opus for design and final review. Flag changes involving multiple tables, backfills, destructive operations, locks, triggers, permissions, or retained-release compatibility. Review rollback and failure recovery before writing SQL. See [migration instructions](../contracts/README.md#apply-migrations).

### Assigning work

- **Lead agent.** Check existing worktrees and name the files each agent owns. Follow the global delegation rules for implementation. Keep a small read-only question with the lead when delegation is optional.
- **Parallel workers.** Split independent deliverables after agreeing on interfaces. For example, one worker can build the archive reader while another writes synthetic fixtures. Keep tightly coupled changes together. Serialize edits to shared schemas, migrations and plan indexes.
- **Worker brief.** Give each worker one objective, the relevant contract or commit, allowed files and data, exclusions, validation commands and stop conditions. Use the implementation tier by default. Reserve deeper reasoning for a specific unresolved risk. Workers report changed files, test results and blockers to the lead without delegating further or pushing.
- **Single writer.** The lead coordinates integration, shared validation and any separately authorized ledger registration, migration or release. A separate worktree still shares the lab, credentials and databases. Workers use isolated fixtures and temporary outputs.
- **Handoff.** Reuse the approved plan and report only new findings. Once scope and interfaces are settled, implement and test. Reopen planning only for a material conflict with the contract or an authorization boundary.

Use [quickstart](../.codex/QUICKSTART.md) and `make help` for commands. `make check` is the full local gate (Ruff, contracts, quality registry, pytest, strict MkDocs, web lint/typecheck/tests/build, noon dispatcher); pushes of `dev` run the [route that matches the changed paths](../AGENTS.md#workflow), while CI runs everything. Finish with `git diff --check`. CI combines Python-suite coverage with a 60% threshold. Database suites use disposable local clusters, never serving databases.

Substantial work follows a durable Sol-to-Terra contract in `docs/plans/`; review recent logs before editing, preserve unrelated changes, and follow the [branch and commit workflow](../AGENTS.md#workflow). Update status only when current release/week state changes. Historical contracts and dated logs are evidence, not operating authority.

## Site and Stats publication

The site has four tabs: Games (`/`), Teams (`/teams`), Graphs (`/stats`) and Model (`/model`), plus matchup (`/matchup/[gameId]`) and team (`/teams/[team]`) detail pages. Old URLs redirect: `/ratings` permanently to `/teams` with query parameters preserved, `/results` and `/matchup` to `/`, `/performance` to `/model`, `/methodology` to `/model/method`, `/charts` to `/stats`.

Graphs (`/stats`) is published with no feature flag; the former `CFB_CHARTS_ENABLED` gate was removed from the code on 2026-10-25. Graphs still depends on the chart projection tables of the active release.
