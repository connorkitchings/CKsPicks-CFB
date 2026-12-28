# AGENTS.md

Entry point for AI coding assistants working on CKsPicks-CFB (Claude Code, Copilot, Cursor and others). `CLAUDE.md` only points here.

## Read order

1. This file.
2. **V6 research sessions skip `docs/status.md`, `docs/status_history.md` and any logs or linked material that could expose held outcomes.** Start with W2 in the [project roadmap](docs/planning/project-roadmap.md) and the registered research rules. Other sessions read [current status](docs/status.md) for live release IDs, week state and the scoreboard. Never copy run IDs elsewhere.
3. Use the [project roadmap](docs/planning/project-roadmap.md) to identify the next deliverable and its acceptance criteria. Resume the existing contract where applicable.
4. [`.codex/QUICKSTART.md`](.codex/QUICKSTART.md): commands. [`.agent/CONTEXT.md`](.agent/CONTEXT.md): architecture. [`.codex/MAP.md`](.codex/MAP.md): file map.
5. The last three eligible logs in `session_logs/`, then code on demand.

Do not read automatically: `artifacts/**`, `.venv/**`, `scripts/research/**` (unless working there), files over 200 KB, or `session_logs/` older than three days.

## Critical rules

### Credentials and remote access

- **Credential-free by default.** Run documentation work and offline research without credentials: `uv run python scripts/ops/run_scoped.py --scope offline -- <command>`. A plain `uv run` is not credential-free: `cks_picks_cfb.data.base` calls `load_dotenv()` at import, and a worktree reaches the main checkout's `.env`. Never open or read `.env`.
- **Remote reads need explicit owner authorization** (the request, an approved contract or a runbook operation that names the read). This includes indirect access through existing utilities, such as default readers, storage factories and data loaders.
- **Inspect unfamiliar data-loading code before running it:** where it reads from, what it loads and what it caches.
- **Projection is not authorization.** Decoding only some columns, filtering rows or printing only counts does not authorize retrieving a restricted object, because the whole object is retrieved.

### Data root

The durable store is the Cloudflare R2 immutable lake (`CFB_STORAGE_BACKEND=r2`). The local backend (`CFB_STORAGE_BACKEND=local`) reads and writes the external drive named by `CFB_MODEL_DATA_ROOT`. Before an authorized data operation confirm the backend matches the task and the matching credentials (`CFB_R2_*` or `CFB_R2_PREVIEW_*`, checked by name) or mounted drive are present, and never print secrets. Load paths from the environment and fail loudly when unset; never create or read `./data/` in the repository root and never hardcode `/Users/...` or `/Volumes/...` paths.

### Modeling guardrails

- V5 Blitzkrieg is the only operational model; live release IDs and week state are in `docs/status.md`. V4 is [historical evidence](docs/modeling/v4_retrospective.md), not a rollback path. Rollback reactivates a prior verified V5 season release. The accepted model, lineage and limits are in the [V5 status guide](docs/modeling/v5_status.md).
- Training strictly precedes prediction; no target-aware transforms on the full dataset; use `load_point_in_time_data()` for feature work. Development years are 2015-2019 and 2021-2025; skip 2020 in every boundary.
- Markets never enter football measurements, ratings or model selection; they join after forecasting for line comparison and grading. Do not bookmaker-derive features.
- Opponent adjustment happens once, at the measurement layer; do not double-count schedule strength or rating variance. Polls and direct-core models are diagnostic-only; the original Phase 4B retained manifest is prohibited as a forecasting parent.
- V5 model development is complete and accepted. The public 2026 record is one continuous point-in-time record from Week 0 ([record methodology](docs/modeling/record_methodology.md)); six slates are not a prelaunch gate. "Prospective" names freeze provenance only.
- Production activation is automatic when every gate of the weekly automation passes (owner decision, 2026-10-26), after a verified Preview rehearsal; rollback stays owner-only. Further research stays isolated from production bundles, Neon activation and publication until a separate promotion contract is approved; betting decisions are deferred.
- Keep `season`, `week`, `game_id`, `team` keys and consistent `off_*`, `def_*`, `adj_*` prefixes.

## Repository layout

| Component | Location | Notes |
|---|---|---|
| Python pipeline | `src/`, `scripts/`, `conf/`, `tests/` | Python 3.12, `uv`; never move or rename these roots |
| Season engine | `src/cks_picks_cfb/season/`, `scripts/pipeline/run_season.py` | Prepare, verify, release, rollback |
| Research | `scripts/research/`, `conf/research/` | Isolated; see `scripts/research/README.md` |
| Web app | `web/` | Next.js 16, React 19, Tailwind v4, npm; own `package.json` |
| Contracts | `contracts/` | Canonical schema (`schema.sql`, `schema.ts`), team mapping (`teams.py`, `teams.ts`) and append-only migrations (latest 0032, restricted: see `contracts/README.md`) |
| Durable data | Cloudflare R2 | Source of truth; Neon is derived serving state |

Data flow: immutable R2 captures and reconciled Silver inputs, then a hash-pinned revision manifest, then `run_season.py prepare` (measurements, ratings, predictions, grades, verified projections), then Preview rehearsal, then an atomic Production release (automatic when every gate passes) in Neon, then Vercel reads the active release through Drizzle with ISR.

The web copies of `schema.ts` and `teams.ts` in `web/src/lib/` must match `contracts/` exactly (web-only team helpers live in `web/src/lib/team-routes.ts`); `make contracts-check` verifies this. Migrations run only through `scripts/pipeline/migrate_db.py --database-url <verified target>`; `make migrate-db` is disabled.

Site: the 4-tab interface (Games `/`, Teams `/teams`, Graphs `/stats`, Model `/model`, plus `/matchup/[gameId]` and `/teams/[team]`). `/ratings` permanently redirects to `/teams`, preserving query parameters. Matchup pages are on unless `CFB_MATCHUP_ENABLED=0`; `CFB_UI_TEST_MODE=1` serves fixtures. Details in [`web/README.md`](web/README.md).

## Execution principles

One person maintains Stratum CFB with AI assistance. Protect the owner's time and leave room to enjoy the project, learn about football and try new ideas. Use the [project priorities](docs/planning/project-roadmap.md#project-priorities) to weigh the value of a change against the work it creates.

- **Match effort to consequences.** Start with the simplest reliable way to answer the question. Favor inexpensive, reversible experiments. Report what an unsuccessful experiment taught us, even when the model stays unchanged.
- **Consolidate decisions.** Group related questions and approvals where authorization rules allow. Handle routine choices within the approved scope.
- **Finish the selected deliverable.** Work through implementation, testing and fixes within the approved scope. Resolve routine issues without another handoff. Use the task's acceptance criteria to decide when to stop.
- **Justify new prerequisites.** Name what would fail if the work waited. Send non-blocking improvements to the [existing backlog](docs/planning/offseason-2027-backlog.md). Document known limitations and close the deliverable when its criteria pass.
- **Keep the solution simple.** Reuse existing tools and checks. Question unnecessary complexity, including steps introduced by earlier agents. Add automation or abstraction when it addresses a concrete risk or offers a measurable benefit.
- **Justify each new safeguard.** Name the specific failure it would prevent, explain why existing protections are insufficient, and show why the risk warrants the added work and ongoing maintenance.
- **Respect settled decisions.** Reopen a decision when new evidence changes its assumptions. Use independent review at consequential integration, scientific, security and operational boundaries.

All data integrity, security, reproducibility, research, validation and owner approval requirements still apply.

## Workflow

- **Branches:** `main` is production (Vercel deploys from it); `dev` is the working branch, and day-to-day work happens on the local `dev`, committed as it goes. A separate local branch or worktree (convention: `.worktrees/<name>`) is optional, for parallel agents or risky work; merge it back into local `dev` and delete it. Release by a pull request from `dev` into `main` merged with a merge commit (not squash, not fast-forward); scheduled workflows run only from `main`. There are no pull requests into `dev`.
- **Pushing `dev`:** finish the work locally first: commit as work completes, run focused checks as described under [Validation](#validation), update docs and the implementation contract. When the owner says the work is ready, `git fetch origin`, rebase local `dev` onto `origin/dev` (the weekly automation also commits to `dev`, so it may have moved), then `git push origin dev` once; the `pre-push` hook checks the rebased tree. Before pushing, run `gh run list --workflow weekly-season-update.yml --status queued` and then `gh run list --workflow weekly-season-update.yml --status in_progress` (`gh` takes one `--status` per call): do not push while a weekly run is active (its push step is rejected if `origin/dev` moves, which stops that run), and avoid code pushes (`scripts/`, `src/`, `conf/`, `contracts/`) on Sunday 17:00-19:30 UTC and during the Monday runs unless the owner says so, because the automation executes whatever is on `dev`. Never force-push `dev`. Do not push work in progress; CI runs on the push. Delegated workers commit locally and never push; the orchestrator pushes after verifying. A release candidate pins its commit locally and does not need to be pushed first. `main` changes only through the `dev` into `main` release PR.
- **Local push gate:** run `make hooks` once (sets `core.hooksPath` to `.githooks`, shared by every worktree) and `make web-install` once per clone or worktree. The `pre-push` hook then runs `make pre-push` on pushes of `dev`, which picks checks from the pushed range (`scripts/ops/pre_push_route.py`). Every push gets `check-quick` (ruff, contracts, quality registry) and `repo-tests`. Documentation adds `mkdocs --strict`; `web/` adds the web checks and `make web-e2e`; `ops/noon-dispatch/` adds its Node tests; isolated research adds no tests (see [Validation](#validation)). Anything else (shared code, weekly operations, dependencies, validation tools, unknown paths) runs `make check`, as do hash-pinned documents and research scripts referenced from outside research; code or data under `docs/` also runs its `test_*.py` files. Changes to `contracts/teams.ts`, `contracts/schema.ts`, `contracts/projection_sets.json`, `Makefile` or `.github/workflows/ci.yml` also run `make web-e2e`. CI stays comprehensive. A push that runs `web-e2e` leaves a `CFB_UI_TEST_MODE=1` fixture build in `web/.next` (gitignored); never serve it as real data. The hook stops the push when it finds a queued or in-progress weekly run; if `gh` is missing or its query fails, it does not block, so the manual check above still applies. Use `--no-verify` only with the owner's explicit OK.
- **Substantial work** (architecture, data/model lineage, schemas or migrations, production behavior, security, multi-subsystem) uses Sol planning, then Terra implementation: plan with `.agent/skills/plan-session/`, persist the approved contract at `docs/plans/YYYY-MM-DD/<slug>.md`, then implement in a fresh task with `.agent/skills/implement-plan/`. Localized changes use the fast path. Lifecycle rules are in [`docs/plans/index.md`](docs/plans/index.md); strategic roadmaps stay in `docs/planning/`.
- **Weekly update:** follow the [weekly runbook](docs/ops/weekly_runbook.md), the sole operational authority (it also covers the unattended GitHub Actions run, `weekly-season-update.yml`, and its gates): `make season-close-week` (the incremental rollover), `season-prepare`, `season-release`, `season-rollback`. `season-revision` is the full-history repair path and refuses to run without `FULL_HISTORY=1`. Reconcile the full FBS schedule against fresh spread and total coverage; prior null lines do not prove the provider lacks lines. Commit pinned inputs before preparing from a clean tree and do not commit between prepare and the last release. Production rollback needs the owner credential. Legacy `weekly`, `publish-week`, `freeze-week` and `close-week` targets refuse execution.
- **Start a session:** documentation and offline research need no credentials; otherwise verify only the storage the authorized task needs.
- **End a session:** write `session_logs/YYYY-MM-DD/NN-slug.md` from [`session_logs/TEMPLATE.md`](session_logs/TEMPLATE.md); run validation scoped to the change; do not broad-format a dirty worktree; update docs and the implementation contract when behavior changed and `docs/status.md` when week state changed; commit locally on `dev`, and push only when the owner says it is ready (see Pushing `dev` above); Production database changes, Production releases and rollback still need the owner's explicit go-ahead.
- **Skills:** [`.agent/skills/CATALOG.md`](.agent/skills/CATALOG.md) (start-session, plan-session, implement-plan, end-session).

## Validation

- During implementation, run focused tests and checks for the affected code and interfaces. At the end of a completed implementation contract or cross-subsystem integration milestone, validate what a push would select (shared code selects the full suite), and follow any explicit contract gates. When an authorized push follows immediately, rely on the `pre-push` hook for those checks. Run standalone `make pre-push PRE_PUSH_RANGE=<base>..HEAD` when no push is imminent, or when a contract or the owner requires it. Focused tests, including research tests, are still run and recorded either way.
- A research-only push runs no research tests locally. The implementer runs the relevant tests, including ones outside `tests/research/` and `tests/ratings_lab/` that import the changed code, and records the commands and results in the session log before pushing.
- Documentation-only and localized fast-path changes use scoped validation (for example, strict MkDocs, relevant tests and `git diff --check`). Avoid repeating `make check` after each edit, worker handoff or documentation update. Reuse the completed full-suite result when subsequent changes do not affect its tested behavior; run the appropriate checks for those changes.
- The full pre-push, release and CI gates described above still apply. A failed affected check must be resolved before the applicable gate is considered passed.

```bash
make check-quick  # ruff, contracts, quality registry
make check    # full local gate: ruff, contracts, quality registry, pytest, mkdocs --strict, web lint/typecheck/unit tests/build (no browser tests)
make web-e2e  # browser-test step of Web CI: fixture build + Playwright; required before any dev to main release that touches web/
make test     # Python tests only
uv run pytest tests/<file>.py
```

`make help` lists every target. Run scripts with `PYTHONPATH=src:.` from the repository root (or `uv run`).

## Troubleshooting and pitfalls

- **Missing data or path errors:** check `CFB_STORAGE_BACKEND`, `CFB_MODEL_DATA_ROOT` and that the drive is mounted (`ls /Volumes/`); confirm the script reads the environment rather than a hardcoded path.
- **Prepare or release refusal:** confirm revision URIs and SHA-256s, the intended wrapper and exact score exceptions. Prepare needs a clean tree and release needs the same commit. Read `season_verification_v2` failures and follow the runbook; never bypass gates.
- **Training on 2020 or leaking future data:** exclude 2020 from all V5 and research inputs; use point-in-time loading for temporal splits.
- **Screenshots of gated pages:** `next start` returns the 404 page for gated routes, so open them with their flag (for example `CFB_MATCHUP_ENABLED=1`) plus `CFB_UI_TEST_MODE=1` and look at the image before sending it.
- **Raw `db.execute()` in the web app:** the Neon HTTP driver returns `{ rows }`, not an array. Use `existsFrom`/`rowsOf` from `web/src/lib/db-result.ts`. Fixture mode bypasses the database, so check optional-table features once against a real Preview database.
- **Correlated subqueries in drizzle selects:** in a single-table select `${table.col}` renders unqualified and binds to the inner alias. Qualify outer references with the table name (see `web/src/lib/tie-sql.ts`) and verify against real data.

## Links

[`README.md`](README.md) | [`docs/index.md`](docs/index.md) (authority map) | [rating requirements](docs/modeling/rating_system_requirements.md) | [measurement catalog](docs/modeling/measurement_catalog.md) | [betting policy](docs/modeling/betting_policy.md) | [decision log](docs/decisions/decision_log.md) | operational config in `conf/season/2026/`
