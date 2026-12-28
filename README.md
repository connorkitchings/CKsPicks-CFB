# Stratum CFB

Stratum CFB forecasts college football spreads and totals and publishes team and game analytics. The Python V5 season engine uses an immutable Cloudflare R2 lake, Neon Postgres and a Vercel web app.

The public product is **Stratum CFB**. Repository, package, infrastructure identifiers and the existing website address retain their technical names. See the [brand decision](docs/decisions/2026-10-27-stratum-cfb-brand.md).

## Project philosophy

Stratum CFB is a personal project built by one person who enjoys college football, statistics and software engineering. It’s a place to explore questions about the game, build better forecasts and understand why a prediction held up or fell short. An experiment that teaches us something about football is worthwhile even when it leaves the model unchanged.

Published results should be honest, reproducible and clear about their limits. The tools and weekly routines should be practical for one person to maintain.

## Project objectives

- Improve forecast accuracy and explain the football factors behind each prediction.
- Compare models using only information available at each forecast cutoff. Preserve the inputs and published forecasts needed to reproduce and audit the results.
- Prioritize the current season and clearly distinguish historical reconstructions from predictions published before kickoff.
- Keep weekly releases reliable and affordable through automation that is straightforward to maintain.

The [project roadmap](docs/planning/project-roadmap.md) sets priorities and defines when each deliverable is complete.

## Current status and operations

See [`docs/status.md`](docs/status.md) for the active release, week state and published scoreboard. [V5 model development is complete and accepted](docs/modeling/v5_status.md). The 2026 record is one continuous point-in-time V5 record from Week 0 ([record methodology](docs/modeling/record_methodology.md)); six slates are not a prelaunch requirement. V4 is historical evidence, documented in the [V4 retrospective](docs/modeling/v4_retrospective.md), and is no longer an operational model.

V6 research sessions: follow the research restriction in [`AGENTS.md`](AGENTS.md); do not open `docs/status.md`.

The [weekly runbook](docs/ops/weekly_runbook.md) is the sole operational authority. `build_season_revision.py` produces pinned inputs; `run_season.py prepare` recomputes and verifies the season; `run_season.py release` stages and atomically activates its serving projections. Preview rehearsal is mandatory before Production activation. Rollback reactivates a prior verified V5 season release through the owner credential. Legacy publish/freeze/close commands refuse execution.

Revision manifests and score exceptions must be committed before preparing from a clean tree. Do not commit between prepare and the last release: release requires the exact prepared commit. Agents commit locally on `dev`; the owner decides when `dev` is pushed, and Production releases through the `dev` into `main` release PR. Production activation is automatic when every gate passes (see [`docs/ops/weekly_runbook.md`](docs/ops/weekly_runbook.md)); rollback is owner-only.

Site version and history: [`CHANGELOG.md`](CHANGELOG.md).

## Modeling and research

V6 work is paused. When it resumes, [check the data foundation](docs/planning/project-roadmap.md#foundation-and-replay-review) for a week-by-week 2026 comparison with V5. Keep the registered 445-game evaluation and the 2027 forward test distinct.

```text
verified football data → validated measurements → opponent adjustment
→ continuous team ratings/state → spread/total forecast
→ point-in-time evaluation → timestamped line comparison
```

V5 Blitzkrieg is the only operational model. Research uses 2015–2019 and 2021–2025 as development evidence and excludes 2020. Market lines enter only after football forecasting. Research remains isolated from serving and publication until separately promoted; betting decisions are deferred. Started and reconstructed games remain visible on the Games tab because forecasts use pre-cutoff observations; grades use the best eligible pre-kickoff quote under the record methodology.

## Documentation

- [Documentation home](docs/index.md)
- [Weekly runbook](docs/ops/weekly_runbook.md)
- [V5 status guide](docs/modeling/v5_status.md)
- [Rating requirements](docs/modeling/rating_system_requirements.md) and [measurement catalog](docs/modeling/measurement_catalog.md)
- [Project roadmap](docs/planning/project-roadmap.md) for current priorities
- Historical context from the [December 22 project review](docs/planning/project-review-2026-12-22.md) and [earlier research roadmap](docs/planning/data-first-football-forecasting-roadmap.md)
- [Implementation contracts](docs/plans/index.md) and the [documentation archive](docs/archive.md)
- [AI assistant guide](AGENTS.md)

## Local setup and checks

```bash
uv sync
npm --prefix web install
make help     # every available target
make check-quick  # ruff, contracts, quality registry
make check    # full local gate: ruff, contracts, quality registry, pytest, mkdocs --strict, web lint/typecheck/tests/build, noon dispatcher
```

Pushes of `dev` run the checks that match what changed; see [AGENTS.md](AGENTS.md#workflow).

The web app has four tabs: Games, Teams, Graphs and Model. See [web development](web/README.md).

Use `CFB_STORAGE_BACKEND=r2` with the intended environment wrapper for lake operations. The local backend requires `CFB_STORAGE_BACKEND=local` and an accessible external `CFB_MODEL_DATA_ROOT`; never create repository-local `./data/`. Credentials come from the Keychain wrappers and must not appear in logs. See [web development](web/README.md) and the [quickstart](.codex/QUICKSTART.md).

## CI

CI runs Ruff, contracts, the data-quality registry check, strict MkDocs, Python tests with a 60% coverage gate (including rating-publication and database suites) and the web checks. Database tests use disposable PostgreSQL instances; never point `TEST_DATABASE_URL` at a serving database. V4 is documented only in the [retrospective](docs/modeling/v4_retrospective.md).
