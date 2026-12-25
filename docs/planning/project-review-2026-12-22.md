# Project review — December 22, 2026

> **Dated evidence (2026-12-25):** prices and sizes below were checked or measured on 2026-12-22 and are not billed usage. The statement that the current roadmap phase order stays binding is superseded by the [realigned project roadmap](project-roadmap.md).


## Executive assessment

Stratum CFB has a working V5 production system, immutable versioned football data, an atomic serving release process, and emerging archive and restoration tooling. The Neon Launch upgrade removes the former Free-plan storage bottleneck. It creates room to review retention and build a queryable historical product, but does not establish recovery of historical forecasts or the cost of keeping every release indefinitely.

On December 22 the owner approved a comprehensive storage and pipeline review, cost-efficient reliability, and a current-season-first website with full 2025 analytics and explicitly labeled reconstructed forecasts followed by complete 2026-to-date coverage. Earlier seasons can be added individually. This review proposes technical direction for approval. The current roadmap, V5 model and operational gates continue to govern until their respective contracts change.

## Current architecture and evidence

```mermaid
flowchart LR
  P[Provider captures] --> B[R2 Bronze]
  B --> S[R2 versioned Silver]
  S --> R[Hash-pinned season revision]
  C[Neon catalog] --> R
  R --> M[Prepare: measurements, ratings, forecasts, grades]
  M --> V[Verification and serving projections]
  V --> A[Preview rehearsal]
  A --> D[Production activation]
  D --> W[Vercel website]
  M --> H[R2 release archive]
  D -. activation metadata .-> C
```

The archive edge represents existing archive tooling; weekly orchestration does not yet guarantee that edge. The following audit is based on the committed local tree and existing evidence, not a fresh inspection of live systems.

| Layer | Current evidence and code | Review finding |
|---|---|---|
| Capture | `data/lake.py`, [historical inventory](../data/historical_data_inventory.md), `catalog.source_captures` | Content-addressed normalized provider records and observation metadata coexist with compatibility raw partitions. Exact response bytes versus normalized records must be distinguished. Audit whether compatibility paths still have consumers before consolidating. |
| Transform | `scripts/pipeline/build_silver.py`, `build_history_silver.py`, `build_season_revision.py`, `catalog.dataset_versions` | Immutable versions and explicit parents support point-in-time use. Catalog and capture registration are critical control state. Prove independent reconstruction of catalog records and lineage from durable objects. |
| Forecast | `season/inputs.py:read_ref`, `load_inputs`, `run_season.py prepare` | Input SHA verification, sealed V5 and earlier-only information are valuable boundaries. Keep market joins downstream. Evaluate repeated measurement computation and cache keys before altering the controller. |
| Orchestration | `scripts/ops/weekly_automation.py`, `.github/workflows/weekly-season-update.yml` | Unified controller, atomic activation, Preview rehearsal, pinned commit, and automated gates are strengths. Workflow uploads receipts, but does not yet archive every prepared bundle. |
| Archive | `season/archive/` and [disposition register](../plans/2026-12-20/n1d-release-disposition-register.md) | Ten eligible bundles and 14 bindings were restored. Five Neon-only bindings were preserved but remain prune-blocked, four have CSV export evidence, nineteen are metadata-only. Bundle absence and game forecast absence are different. Step 1.4 is needed. |
| Serving | `contracts/schema.sql`, `web/src/lib/season-release-context.ts`, `publication.ts` | The release context supports per-season active rows, but ALLOWED_SEASONS is currently [2026]. Historical season selection needs explicit publication scope, context and cache tests, plus data certification. CFP is a distinct static publication path. |
| Research | [V6 program](v6-research-program.md), [Phase F readiness](../plans/2026-12-21/v6-phase-f-readiness-review.md) | Isolated research and controlled release identities are intentional. Changing the evaluation estimand, access holds or promotion requires separate approval. |
| Operations | [Weekly runbook](../ops/weekly_runbook.md), [status](../status.md) | Emergency prunes recovered capacity in 2026; Launch removes that immediate ceiling. Recovery still requires independently verifiable history and owner-controlled rollback. |

## Storage architecture options

| Design | Benefits | Costs and failure modes |
|---|---|---|
| R2 authoritative, Neon rebuildable projections (current intent) | Low-cost immutable objects, reproducible Parquet reads, consistent atomic serving | Catalog or activation metadata may be lost if recovery is incomplete. Historical interactive queries require materialization. |
| Neon authoritative relational history, R2 archives | SQL transactions, constraints, indexed queries and straightforward joins | Raw and play-level versions become expensive to index and retain; a latest-row schema cannot recover earlier observations. Requires temporal schema, reproducible exports, independent archive, and migration of existing pinned loaders. |
| Hybrid by data class (recommended for further design) | Immutable captures and artifacts remain affordable; Neon supports compact game history, searchable metadata and serving | Cross-store consistency requires explicit writer ownership, publication receipts, idempotent replay and recovery tests. |

Proposed authority matrix for the hybrid option:

| Data class | Durable evidence | Operational access |
|---|---|---|
| Provider observations, plays, drives, roster/recruiting snapshots | R2 immutable objects and capture metadata | Projected Parquet for batch reads |
| Silver/Gold datasets, code/config/model and revision manifests | R2 hash-pinned versions plus Git code/config | Catalog and version lookup in Neon |
| Forecasts and original line snapshots | Immutable publication/reconstruction event records in R2 | Indexed game-level history in Neon |
| Results, grades and corrections | Append-only observations and supersession events in R2 | Current and historical SQL views |
| Active release, activation and rollback | Durable release and activation receipts | Atomic Neon release pointer and history |
| Large repetitive chart, matchup and rating projections | Verified reproducible release archives | Retained current and rollback-ready Neon projections |

A single logical identity and write path per event matters. Design archive-before-activation where feasible and durable activation acknowledgment/reconciliation afterward; do not create two independent authorities that can disagree. Before removing serving data, restore into a disposable database from archive alone, verify counts and hashes, and independently demonstrate catalog and active-release reconstruction.

## Cost and capacity

Public vendor rates checked 2026-12-22: [Neon Launch pricing](https://neon.com/pricing) lists $0.106/CU-hour and $0.35/GB-month; [Neon branching](https://neon.com/docs/introduction/branching) describes a configurable restore window up to seven days and history-dependent storage. [Cloudflare R2 pricing](https://developers.cloudflare.com/r2/pricing/) lists Standard at $0.015/GB-month, with a [2027 rate change to $0.0185](https://developers.cloudflare.com/changelog/post/2026-12-08-r2-pricing-update/) (March 15 for existing pay-as-you-go subscriptions).

Historical pre-Launch observations include 75–90 MB logical growth per release per branch and post-compaction database sizes of roughly 308–356 MB. Ten canonical archived bundles deduplicated to about 44 MiB in 118 compressed blobs; the one preserved serving export was about 269 MB. These measurements are not current billed usage.

Illustrative scenarios at published rates, before branch sharing, indexes, history, billing units, or included usage:

| Scenario | Approximate incremental logical storage | Monthly Neon storage at full rate |
|---|---:|---:|
| 10 full releases per branch (two branches) | 1.5–1.8 GB | $0.53–0.63 |
| 35–40 releases per year in both branches | 5.25–7.2 GB | $1.84–2.52 |
| Example 10 GB retained | 10 GB | $3.50 |

Ten GB of R2 Standard at the 2027 rate is $0.185/month before included usage and requests. Compute can dominate: 0.25 CU for 300 active hours is $7.95, and 0.25 CU for 730 hours is $19.35. Actual workload, autoscaling, branch usage, history and data transfer drive the bill.

Before choosing retention, collect account-level billed storage and CU-hours, branch logical size and change rate, actual history window, autosuspend settings, R2 object size/request metrics and alert settings. Use existing read-only operational access under its approved scope or owner-provided sanitized dashboard measurements. Set a monthly target and growth alerts based on the observed workload. Keep enough local rollback releases for recovery needs and archive all eligible runs before pruning. Proposed recovery objectives for approval: no loss of verified publication events and a rehearsed same-day reconstruction of serving and catalog state, plus a measured fast rollback target. No numeric retention limit or spend cap is established by this review.

## 2025 and 2026 product milestone

The [historical inventory](../data/historical_data_inventory.md) records 888 2025 FBS-involved games and 892 for the then-current 2026 capture. Counts describe recorded inventory, not the final certified website universe; reconcile against Step 1.4 and the separate CFP scope. Full coverage requires team identities, schedules, outcomes, team and game measurements, ratings, and applicable forecasts and markets, including honest missing coverage.

- Current-season default, explicitly selected historical season, consistent Games, Teams, Graphs and Model views and deep links.
- 2025: historical football analytics plus class B reconstructed forecasts with model identity, cutoff, training boundary and provenance. V5 fitted through 2025 cannot provide independent 2025 forecasts using that final fit. A legal historical training/control procedure must be approved; retrospectively sourced market lines remain labeled and limited to their permitted use.
- 2026: class A authentic published forecasts and grades where verified, separate class B reconstructions where useful, class C prospective freezes where independently established. Keep the official public record separate from reconstructed results and report gaps. CFP and regular-season population policies must be explicit.
- Model and team ratings labels must identify the actual model/measurement version, including changes in EPA methodology. Later corrections append history instead of overwriting originals.

Before opening site access, reconcile certified game identities and coverage matrices, test season scoping and caching, verify public record separation, labels and missing-data UI, prove rollback and browser coverage. Earlier years are incremental follow-on releases; no presumption of historical forecast availability.

## Prioritized pipeline work

| Order | Candidate | Acceptance evidence |
|---|---|---|
| 1 | Complete approved Step 1.4 A1 and outcome-blind coverage | Verified inventory and named unknowns; no held data access or false absence claims. |
| 2 | Decide authority/recovery model and permanent history schema (Step 1.5) | Data-class authority and event identities documented; replay and catalog recovery verified; cost model and 2025/2026 projection scope approved. |
| 3 | Archive every weekly run and activation evidence (Step 1.6) | Idempotent archive, durable receipt, restore test and failure/retry behavior before workflow success. |
| 4 | Safe retention and pruning (Steps 1.7–1.8) | Restore-gated, protects active/rollback targets; measured capacity/cost and recovery drill; no raw history removed. |
| 5 | Evaluation methodology and reconstruction contract (roadmap Phase 2) | Legal cutoff/training rules and separate evidence classes; neutral-site and identity requirements; no unauthorized Phase F access. |
| 6 | Certified 2025/2026 historical projections and publication | Explicit season scope, coverage and provenance checks, Preview rehearsal and browser tests. |
| 7 | Targeted pipeline simplification | Audit duplicate raw readers, retired scripts and targets, cache invalidation overhead and repeated projection provenance. Use call-graph/dependency tests and exact projection/forecast parity before consolidating. |
| 8 | Continue V6 and 2027 sequencing | Registered methodology and candidate gates determine promotion; reliable archives and historical product provide foundations. |

This is a proposal for follow-on contracts, not a change to the roadmap's binding phase order. Pipeline simplification should favor fewer supported entry points and verified reuse of existing interfaces; avoid a lake-to-database rewrite without measured benefit. Prioritize integration of existing archive tooling and recovery of catalog metadata before risky schema or controller changes.

## Decisions needed after the review

1. Approve or revise the hybrid authority matrix and recovery objectives.
2. Measure actual Launch and R2 usage; select retention, budget alerts and recovery targets.
3. Confirm 2025 reconstruction methodology and separate historical product contract after Step 1.4 and Phase 2 rules are settled.
4. Decide which simplifications justify implementation based on measured cost, failures, runtime or developer burden.

Keep the paused A1 worktree and its approved read-only credential gate intact. The review intentionally leaves live account usage, full game coverage and model evaluation unverified. No remote state, pipeline, schema, research protocol or deployment behavior changes are authorized by these findings.
