# Stratum CFB Documentation

Stratum CFB forecasts college-football spreads and totals with the V5 Blitzkrieg season engine, an immutable Cloudflare R2 lake, Neon serving projections and a Vercel web app.

## Start here

| Task | Where to start |
|---|---|
| Understand the project | Project objectives in the repository `README.md` and the [V5 status guide](modeling/v5_status.md) |
| Choose the next deliverable | [Project roadmap](planning/project-roadmap.md) for priorities, dependencies and completion criteria |
| Resume approved work | The [implementation contract](plans/index.md) and the latest relevant handoff in `session_logs/` |
| Develop or evaluate V6 | [W2 model research](planning/project-roadmap.md#9-w2-model-research), the [model specification](planning/v6-model-specification.md) and the [registered protocol and amendments](plans/2026-11-12/02-offseason-research-protocol.md). Skip the live status page and any handoffs containing held outcomes. |
| Run weekly operations | [Weekly runbook](ops/weekly_runbook.md) and [current status](status.md) |
| Work on infrastructure or history | [W1 data and operations](planning/project-roadmap.md#8-w1-data-and-operations), [repository boundaries](architecture/repository_boundaries.md), [data platform](architecture/data_platform_2026.md) and [architecture blueprint](planning/data_architecture_blueprint.md) |
| Develop the website | [W3 website and historical product](planning/project-roadmap.md#10-w3-website-and-historical-product) and the repository's `web/README.md` |
| Track deferred improvements | [Offseason backlog](planning/offseason-2027-backlog.md) |
| Understand a previous decision | [Decision log](decisions/decision_log.md) and [December 22 project review](planning/project-review-2026-12-22.md) |

## Current authority

[Current status](status.md) owns live release IDs, week state and the scoreboard. [V5 model development is complete and accepted](modeling/v5_status.md). The public record is one continuous point-in-time V5 record from Week 0; [record methodology](modeling/record_methodology.md) explains forecast cutoffs, market selection and grading. V4 is [historical evidence](modeling/v4_retrospective.md), no longer an operational model. Six slates are monitoring evidence, not a prelaunch gate.

The [weekly runbook](ops/weekly_runbook.md) is the sole operational guide: build a revision, commit pinned inputs, prepare from a clean tree, rehearse in Preview and activate the verified atomic release automatically when all weekly automation gates pass, or under the approved manual release procedure. Rollback selects a prior verified V5 season release. Old publish/freeze/close runbooks are archived history.

For model development, see [rating requirements](modeling/rating_system_requirements.md), [evaluation policy](modeling/evaluation.md), [ratings laboratory](research/ratings-lab-v1.md) and [research capture](ops/data_first_capture.md).

## Data documentation

The data authority is the immutable Bronze/Silver/Gold platform with strict point-in-time provenance: the [data platform](architecture/data_platform_2026.md), [point-in-time pipeline](architecture/cfbd_point_in_time_pipeline.md), [historical data inventory](data/historical_data_inventory.md) and [ingestion guide](data/ingestion_guide.md). Rating work uses the [measurement catalog](modeling/measurement_catalog.md) for football meaning, exposure, provenance and eligibility. [Known data issues](data/known_issues.md) lists open and resolved data-quality issues. Historical provider and transformed-schema prose lives in the [documentation archive](archive.md), not as current schema authority.

Markets never inform football measurements, ratings or prediction selection. They enter after forecasting for line comparison and grading. Research requires separate promotion before changing serving behavior; betting decisions are deferred.

## Documentation policy

The [V6 progress log](planning/v6-roadmap.md), [first experiment](plans/2026-11-19/pooled-team-score-totals-diagnostic.md), [research roadmap](planning/data-first-football-forecasting-roadmap.md) and [2026 roadmap](planning/roadmap.md) document earlier work. Use the [project roadmap](planning/project-roadmap.md) for current priorities. [Archived documentation](archive.md) preserves dated V2/V4 research, superseded operations and completed plans as evidence. Session logs under `session_logs/` are chronological records rather than current operating instructions.
