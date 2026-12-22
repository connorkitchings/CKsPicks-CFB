# Stratum CFB Documentation

Stratum CFB forecasts college-football spreads and totals with the V5 Blitzkrieg season engine, an immutable Cloudflare R2 lake, Neon serving projections and a Vercel web app.

## Current authority

[Current status](status.md) owns live release IDs, week state and the scoreboard. [V5 model development is complete and accepted](modeling/v5_status.md). The public record is one continuous point-in-time V5 record from Week 0; [record methodology](modeling/record_methodology.md) explains forecast cutoffs, market selection and grading. V4 is [historical evidence](modeling/v4_retrospective.md), no longer an operational model. Six slates are monitoring evidence, not a prelaunch gate.

The [weekly runbook](ops/weekly_runbook.md) is the sole operational guide: build a revision, commit pinned inputs, prepare from a clean tree, rehearse in Preview and activate the verified atomic release automatically when all weekly automation gates pass, or under the approved manual release procedure. Rollback selects a prior verified V5 season release. Old publish/freeze/close runbooks are archived history.

## Start here

Strategic ordering, phase status and the next action live in the [project roadmap](planning/project-roadmap.md). For V6, start with the [pregame forecasting roadmap](planning/v6-roadmap.md), then follow the [first experiment](plans/2026-11-19/pooled-team-score-totals-diagnostic.md) to see how the team-score question will be tested.

- [V5 status guide](modeling/v5_status.md) — accepted model and lineage boundaries.
- [Weekly runbook](ops/weekly_runbook.md) — environments, revision/prepare/release and rollback.
- [Repository boundaries](architecture/repository_boundaries.md) — dependency direction and compatibility rules.
- [Data platform](architecture/data_platform_2026.md) — immutable source lineage and derived serving data.
- [December 22 project review](planning/project-review-2026-12-22.md) — Neon Launch economics, architecture options, pipeline priorities and 2025/2026 historical product direction.
- [Football data architecture blueprint](planning/data_architecture_blueprint.md) (architecture guidance; ordering lives in the [project roadmap](planning/project-roadmap.md)) — approved roadmap, revised 2026-10-29: Stage 1a operational safeguards, web read performance, shared descriptive facts and read-shaped projections; the repair CLI (1b) and temporal profiles (4B) are deferred. Implementation and data-operation gates stay separate.
- [Rating requirements](modeling/rating_system_requirements.md) and [measurement catalog](modeling/measurement_catalog.md) — football meaning, provenance and eligibility.
- [Ratings laboratory](research/ratings-lab-v1.md) and [research capture](ops/data_first_capture.md) — isolated research workflows.
- [Research roadmap](planning/data-first-football-forecasting-roadmap.md) and [2026 roadmap](planning/roadmap.md) — historical records of research direction and execution; current ordering lives in the [project roadmap](planning/project-roadmap.md).
- [Evaluation policy](modeling/evaluation.md) — chronology and evidence boundaries.
- [Implementation contracts](plans/index.md) — task authorization and lifecycle.
- [Decision log](decisions/decision_log.md) — architectural and publication decisions.

## Data documentation

The data authority is the immutable Bronze/Silver/Gold platform with strict point-in-time provenance: the [data platform](architecture/data_platform_2026.md), [point-in-time pipeline](architecture/cfbd_point_in_time_pipeline.md), [historical data inventory](data/historical_data_inventory.md) and [ingestion guide](data/ingestion_guide.md). Rating work uses the [measurement catalog](modeling/measurement_catalog.md) for football meaning, exposure, provenance and eligibility. [Known data issues](data/known_issues.md) lists open and resolved data-quality issues. Historical provider and transformed-schema prose lives in the [documentation archive](archive.md), not as current schema authority.

Markets never inform football measurements, ratings or prediction selection. They enter after forecasting for line comparison and grading. Research requires separate promotion before changing serving behavior; betting decisions are deferred.

## Documentation policy

Current authority lives in the pages above. [Archived documentation](archive.md) preserves dated V2/V4 research, superseded operations and completed plans as evidence. Session logs under `session_logs/` are chronological records rather than current operating instructions.
