# Project Roadmap

Status: Authoritative strategic roadmap. Last updated 2026-12-22. Active phase: Phase 1 — Permanent data foundation.

## 1. Purpose and authority

This is the one procedural roadmap for the project, independent of which agent or person works on it. It governs ordering, phase status and the next action. It does not govern the following, which keep their own owners:

- The V6 model definition: [`v6-model-specification.md`](v6-model-specification.md).
- Research rules: the [offseason research protocol](../plans/2026-11-12/02-offseason-research-protocol.md) and its registered amendments.
- Operations: [`weekly_runbook.md`](../ops/weekly_runbook.md).
- Live state (runs, weeks, scoreboard): [`status.md`](../status.md).

Conflict rule: registered research rules win over this roadmap until a methodology contract changes them.

How sessions use this roadmap:

- Consult it first and identify the active phase.
- Advance that phase's next concrete deliverable before opening unrelated downstream initiatives.
- Do not create competing or redundant implementation plans. New work attaches to a phase row below and, where it changes pipeline, schema or Production behavior, gets its own contract in `docs/plans/`.

## 2. Owner direction (accepted 2026-12-21)

Recorded in [`../decisions/decision_log.md`](../decisions/decision_log.md).

- Permanent data foundation first.
- R2 is the durable source of truth. Neon is derived serving data and may be pruned.
- Three separate forms of performance evidence are kept apart (section 4).
- Information boundaries are explicit (section 6).
- Neutral-site games are a requirement of the evaluation methodology (section 7).

## 2.1 December 22 project review

The owner approved a comprehensive architecture and pipeline review after the Neon Launch upgrade, with cost-efficient reliability as the criterion. Website direction is current-season-first, with 2025 full football analytics and explicitly labeled reconstructed predictions, then complete 2026-to-date coverage, followed by earlier seasons incrementally. Production and research boundaries remain unchanged. See the [project review and proposed architecture direction](project-review-2026-12-22.md) for data-class authority options, cost estimates, risks and follow-on contract proposals. The existing Phase 1 ordering and active Step 1.4 A1 implementation continue to govern while proposed architecture changes await approval.

## 3. Why this order

- Pruning and releases must never destroy history, so durable archiving comes before any further pruning or release work.
- Evaluation rules must be settled before more datasets are built under them.
- V6 evaluation needs both the durable data and the settled rules.
- The 2027 strategy needs the V6 conclusions.
- Production readiness for 2027 needs everything above.

## 4. Evidence classes

Three different questions. None replaces another. [`record_methodology.md`](../modeling/record_methodology.md) (lines 11 and 63) already says reconstructed records are not blind forward testing.

| Class | Name | What it contains | Requirements | What it supports |
|---|---|---|---|---|
| A | Published historical record | Predictions as actually published, original lines, publication provenance | Immutable originals; results and corrections appended, never overwriting | Audit of the public record: what the site showed |
| B | Point-in-time historical model evaluation | Predictions generated only with information available at the forecast cutoff | Strict leakage controls; pinned input bytes; reproducibility via deterministic digest; equal information boundaries for every model compared. When it ran matters less than whether inputs were available at the cutoff | Comparative predictive ability under equivalent boundaries. NOT blind forward evidence |
| C | Prospective forward performance | Forecasts frozen and preserved before the games | Freeze records written before kickoff | The 2027 season is the clean test |

## 5. Historical reconstruction as a methodological option

This section describes an option to evaluate, not an instruction. Any use is subject to strict point-in-time availability and leakage protections.

- In principle a whole season can be rebuilt with frozen V5 and historical point-in-time data.
- The Phase F question registered in amendments 19 to 24 is "does V6 beat V5 as served", which needs exact served-forecast provenance (see the [readiness review](../plans/2026-12-21/v6-phase-f-readiness-review.md)).
- A revised question, "does V6 beat V5 on equivalent point-in-time boundaries", may not require exact publication verification. It would be a separate evaluation, and its relation to the public record would be audited separately through class A.
- Amendment 24 stays preserved as currently registered, as do all registered rules, until a future methodology contract explicitly addresses any change. Whether exact publication verification is required for a separate historical model comparison is resolved in Phase 2.
- The "189 of 445" figure measures how many games have verified served-publication evidence. It is not the V6 completion percentage.

## 6. Information boundaries

These restate existing rules; they do not create new ones. Sources: `AGENTS.md`, `.agent/CONTEXT.md`, [`record_methodology.md`](../modeling/record_methodology.md) and the research protocol.

- Measurements and ratings use eligible previous-week information that was available at the cutoff.
- No current-week outcomes and no future information.
- No retrospective data corrections that were unavailable at the cutoff.
- No target-aware transformations.
- Market lines stay out of measurements, ratings, forecast generation and selection. They join after forecasting, for comparison and grading.
- PROPOSED clarification for Phase 2: a missing line affects betting-evaluation eligibility, not raw-forecast eligibility. Today `record_methodology.md` (line 32) leaves a game-target with a missing line ungraded; the proposal would not change that grading rule.

## 7. Team identity and neutral sites

Requirements, proposed for the Phase 2 methodology contract:

- Stable team identifiers across schedule revisions. Partly implemented: the Phase F team frame and identity-keyed outcome alignment.
- Outcome alignment independent of the administrative home/away label.
- A neutral-site symmetry test for future models.
- Evidence: [`v6-week14-parity-root-cause.md`](../plans/2026-12-21/v6-week14-parity-root-cause.md) found that the only observed reversal among the 445 games was a neutral-site championship, and that V5 has no neutral rule.

Whether models systematically depend on the arbitrary home label is an open research requirement. No model change is made now; V5 and the frozen V6 candidates stay as they are.

## 8. Phases

Status values: complete, partial, outstanding. Counts below are deliverable measures only.

### Phase 1 — Permanent data foundation (ACTIVE)

**Goal.** Every retained historical release and the game-level prediction history survive in R2, independent of Neon, and the weekly workflow keeps it that way.

**Status.** Partial. Step 1.1 is done: the N1a to N1d archive tooling is on `dev` (merge `5f76457f`, [integration contract](../plans/2026-12-21/n1-archive-integration.md)) with its tests green locally on PostgreSQL 14; PostgreSQL 16 CI validation awaits an owner-authorized push. Facts marked "per infra-branch docs" come from branch `infra/n1d-historical-backfill` (`5d7d29d3`, kept) and the live inventory, and are not re-verified here.

- Already on `dev`: Neon retention triggers (migration 0025), authentic prospective freeze records (`prospective_week_records`), market-line provenance tags.
- On `dev` since Step 1.1 (live results per infra-branch docs, not re-verified): N1a local archive library; N1b R2 transport with a live synthetic rehearsal; N1c restore into a disposable PostgreSQL with a live synthetic rehearsal; N1d Phase 1 inventory, Phase 2 Bucket Lock, Phase 3 dry run (10 eligible bundles).
- Done: all ten eligible bundles are in the canonical archive and restored, and every 2026 historical release has a recorded disposition ([register](../plans/2026-12-20/n1d-release-disposition-register.md)).
- Partial: the weekly workflow does not call the archive tooling yet (Step 1.6).

**Dependencies and blockers.** Steps 1.1, 1.2 and 1.3 are complete. Step 1.4 has an approved coverage-inventory contract and Amendment A1; the offline implementation and credential provisioning gate precede read-only Neon and lake access.

**Execution sequence.** Order reflects dependencies: 1.2 needs 1.1 or runs alongside it; 1.5 needs the 1.3 and 1.4 findings; 1.7 needs 1.2 and 1.6.

| Step | Deliverable | Completion criterion | Contract |
|---|---|---|---|
| 1.1 | Merge N1a to N1d archive tooling into `dev` | Tooling on `dev`, its tests green. **Done 2026-12-21** (`5f76457f`) | [`n1-archive-integration.md`](../plans/2026-12-21/n1-archive-integration.md) |
| 1.2 | N1d Phase 3 live backfill: pilot `season-2026-85c47f75…`, then the other nine eligible bundles | Each eligible bundle is in R2 and restores into a disposable PostgreSQL with matching readback. Done 2026-12-21: 10 of 10 archived and restored (162 objects, 14 bindings; `session_logs/2026-12-21/n1d-04c-canonical-backfill-remaining.md`) | Exists: `docs/plans/2026-12-20/n1d-historical-backfill.md` on the infra branch |
| 1.3 | Classify every retained historical release | Each is either restored, or explicitly documented as irrecoverable, metadata-only or awaiting an owner decision | Done: [disposition register](../plans/2026-12-20/n1d-release-disposition-register.md), 27 runs and 42 bindings (2026-12-21) |
| 1.4 | Coverage inventory across predictions, results, lines and grades (N1d covers 2026 releases only) | Inventory states, per game, what survives and where | Approved 2026-12-21: [`game-coverage-inventory.md`](../plans/2026-12-21/game-coverage-inventory.md). Phase 0b done 2026-12-22: the CSV export is preserved in R2 under the lock rule (`session_logs/2026-12-22/n1d-08-serving-export-live-preservation.md`). Phase 1 done 2026-12-22: offline coverage module, CLI and tests (`session_logs/2026-12-22/01-step14-phase1-coverage-tooling.md`). Amendment A1 approved 2026-12-22 (readiness review found Phase 2 could not run as approved; adds a read-only lake token and reader hardening): A1 offline code, tests and source checklist complete 2026-12-22 (`session_logs/2026-12-22/05-step14-a1-implementation.md`); readiness gaps closed 2026-12-23; Phase 2 live inventory and Phase 3 report done 2026-12-23 ([report](../plans/2026-12-21/game-coverage-report.md); `session_logs/2026-12-23/02-step14-phase2-3-live-inventory.md`) |
| 1.5 | Game-level prediction history ledger: immutable originals plus append-only results and corrections | History rebuildable from R2 alone for the archived scope | [Step 1.5 contract](../plans/2026-12-23/step15-game-history-ledger.md) in progress. Tracks P and L complete (Production projection verified 2026-12-24). Track O: outcomes appended to the R2 ledger under G4b (2026-12-24); Preview and Production projections verified; 0031 view defects block consumers. |
| 1.6 | N1e: archive each new run inside the weekly automation | Weekly workflow archives every run before it finishes. Today's workflow uploads only receipts, the root cause of the `NEON_ONLY_MISSING_PREPARED` class that will recur in 2027 | New contract |
| 1.7 | N2: supported pruning that refuses without an R2 restore receipt | Prune tool refuses when no matching receipt exists. The backlog now follows this ordering, see [`offseason-2027-backlog.md`](offseason-2027-backlog.md) section F | New contract |
| 1.8 | Neon retention, capacity and recovery drill | Serving releases can be removed without loss of required records; the retention policy fits the Launch plan and workload | Drill procedure inside the 1.7 contract |

**Last completed contract.** [Step 1.4 coverage inventory](../plans/2026-12-21/game-coverage-inventory.md), Amendment A1 (Phases 2 and 3 done 2026-12-23). The historical backfill is complete for the ten eligible bundles.

**Archive coverage versus game-level history.** A successful release archive alone does not establish that every originally published prediction, line, result and grade survives. It is unverified whether original published predictions survive in later bundles. That is why 1.4 and 1.5 are separate deliverables from 1.2.

**Achievable criteria.** Previously irrecoverable releases are classified and documented, not required to be restored. The [disposition register](../plans/2026-12-20/n1d-release-disposition-register.md) classifies all 27 unique 2026 runs and 42 bindings: 14 archived and restored, 5 Neon-only (preserved, prune-blocked), 4 CSV export (preserved), 19 metadata-only. Bundle loss is not prediction loss; game-level survival is Step 1.4.

**Other risks.**

- The local-only 2026-12-13 prune CSV export (about 269 MB, gitignored `artifacts/season/2026/prune-2026-12-13/`) was not durable until 2026-12-22, when it was preserved in R2 (`archives/serving-row-exports/v1/prune-2026-12-13/`, under an Indefinite Bucket Lock rule; readback and restore verified). The local copy is retained. It holds the only serving rows for 4 bindings; integrity was re-verified on 2026-12-21 (52 of 52 files) and the durability requirements are in the [register](../plans/2026-12-20/n1d-release-disposition-register.md) (section 3.3).
- The CFP data file and other outputs published outside the release bundle may not be covered (inference, unverified).

**Acceptance criteria.**

- Every retained historical release is either archived in R2 with a restore receipt matching readback, or classified with a documented reason.
- A game-level history can be rebuilt from R2 alone for the archived scope.
- The prune tool refuses without a restore receipt.
- The weekly workflow archives each run before it finishes.
- The Neon retention and recovery drill demonstrates safe removal of obsolete serving releases. Review capacity and measured paid-plan usage when designing permanent history and retention. The owner moved to Neon Launch on 2026-12-22; the former Free-plan budget is historical context. Verified R2 archival and restoration remain required before pruning.

**Next action.** Owner reviews the corrected [Step 1.4 coverage report](../plans/2026-12-21/game-coverage-report-fbs-involved.md), including its closure section (415 extras confirmed postseason, 2026 still incomplete, CFP ingested). The Actions artifacts are preserved and verified in R2 (`session_logs/2026-12-23/05-actions-artifact-live-preservation.md`). Step 1.5 is in progress. Both R2-only rebuilds passed. Preview migration 0031 and the history load passed independent verification. Production migration 0031 and the history load passed under G3 on 2026-12-24 ([results](../plans/2026-12-23/evidence/track-l-g3/README.md#results)). Outcomes were appended to the R2 ledger under G4b. They are also on Preview and Production ([evidence](../plans/2026-12-24/evidence/track-o-production/README.md)). Next, the owner decides the [next-session plan](../plans/2026-12-24/step15-next-session-plan.md).

### Phase 2 — Evaluation methodology

**Goal.** One methodology contract applicable to V5, V6 and future models.

**Status.** Partial.

- Complete: the record methodology for the published V5 record; protocol amendments 1 to 24 governing V6 Phase F; point-in-time and market-boundary rules scattered across `AGENTS.md`, `.agent/CONTEXT.md` and the protocol.
- Partial: identity-keyed alignment and the team frame exist for Phase F only. The reconstruction policy is drafted in the readiness review (F4) and is not approved.
- Outstanding: a methodology contract defining the three evidence classes; the reconstruction question and its interaction with amendment 24 (including whether exact publication verification is required for a separate historical model comparison); market-grading and missing-line policy; neutral-site and team-identity requirements; a general append-only correction rule (`record_methodology.md` has none); a mapping to existing amendments and a decision on what from the readiness review's D1 to D6 survives.
- Held, not registered: D1, D2, D4 and D5; amendments 25 to 28 and the 443-game mask are NOT registered. D6's accidental exposure disclosure (the 2026-12-21 `status.md` exposure noted in the readiness review) stays documented as an established fact; formal research registration remains deferred.

**Dependencies and blockers.** None technical; sequenced after Phase 1 is moving.

**Acceptance criteria.** An approved methodology contract applicable to V5, V6 and future models; each registered amendment classified as unchanged, clarified or superseded by an explicit future amendment.

**Supporting evidence.** [`v6-phase-f-readiness-review.md`](../plans/2026-12-21/v6-phase-f-readiness-review.md), [`record_methodology.md`](../modeling/record_methodology.md), the research protocol.

**Next action.** After Phase 1 is moving, draft the methodology contract in a planning session. No protocol edit before approval.

### Phase 3 — V6 evaluation dataset

**Goal.** Every game in the V6 comparison has a defensible point-in-time comparison with documented provenance.

**Status.** Partial.

- Complete: 445 frozen forecasts (game parquet `5f9fc3f6…`, team parquet `a14b4e58…`), all 445 preserved with none removed or re-masked; fit and inputs manifests; the 13-entry ledger; the team frame; outcome-blind gate v2.
- Partial: served-publication evidence for 189 of 445 games (one measure of evidence availability only).
- Outstanding: evidence for Week 15 (history read), Week 7 (four games), Weeks 9 to 12 (R2 inputs and rebuild); the choice of whether reconstruction is required (depends on Phase 2); market-coverage validation and leakage checks.

**Dependencies and blockers.** Phase 2 must settle the reconstruction question; Phase 1 supplies the R2 inputs for Weeks 9 to 12.

**Acceptance criteria.** Every included game has a defensible point-in-time comparison with documented provenance under the methodology Phase 2 approves.

**Supporting evidence.** [`v6-provenance-identity-remediation-contract.md`](../plans/2026-12-21/v6-provenance-identity-remediation-contract.md), [`v6-week14-parity-root-cause.md`](../plans/2026-12-21/v6-week14-parity-root-cause.md), [`v6-phase-f-readiness-review.md`](../plans/2026-12-21/v6-phase-f-readiness-review.md).

**Next action.** None until Phase 2 settles the question. D1, D2, D4 and D5 stay held and unregistered; Codex retrieval (D3) stays deferred; all pending amendments, population changes and historical-recovery decisions are held until their phase.

### Phase 4 — V6 performance evaluation

**Goal.** A complete V5-versus-V6 assessment.

**Status.** Not started. The registered machinery (declare, score once, ledger look 14) exists and is blocked on Phase 3.

**Acceptance criteria.** Scores, margins, totals, probabilities, calibration, uncertainty, stability and a separate market evaluation, with registered tests distinguished from exploratory ones, and limitations stated. Exposure disclosures (amendment 24 and the D6 exposure) carry forward.

**Next action.** None until Phase 3 is complete.

### Phase 5 — 2027 model strategy

**Goal.** Choose production and shadow candidates for 2027 and register the forward evaluation.

**Status.** Not started.

**Dependencies and blockers.** Needs the Phase 4 result. Remaining control and promotion requirements (stack and B have no eligible control); neutral-site methodology; registration of the 2027 forward evaluation (2027 stays the clean test).

**Acceptance criteria.** Production and shadow candidates chosen from the Phase 4 conclusions; a registered 2027 forward evaluation (class C).

**Next action.** None until Phase 4 is complete.

### Phase 6 — 2027 production readiness

**Goal.** The 2027 season runs end to end with no loss of history.

**Status.** Partial. Weekly automation, immutable freeze records and a rollback drill exist.

**Outstanding.**

- Archive and restoration verification (Phase 1).
- The close-week replay defect in [`v5-close-week-replay-defect.md`](../plans/2026-12-21/v5-close-week-replay-defect.md), which needs its own contract.
- Website and record consistency.
- An end-to-end preseason rehearsal.
- Site work, previously scheduled for summer 2027 ([November direction](direction-2026-11-14.md)). The [December 22 review](project-review-2026-12-22.md) records the owner's first historical milestone, 2025 and 2026-to-date. Its implementation schedule and contract depend on the foundation and evaluation methodology.

**Acceptance criteria.** Phase 1 complete; the replay defect fixed under its own contract; a passing preseason rehearsal.

**Next action.** Write the contract for the close-week replay defect when scheduled.

## 9. Progress dashboard

Counts are deliverable measures, not documents or commits. "Infra" evidence is on branch `infra/n1d-historical-backfill`; its code is on `dev` since `5f76457f`.

| Phase | Deliverable | Acceptance test | Status | Evidence | Blocker | Next action |
|---|---|---|---|---|---|---|
| 1 | N1d canonical backfill | Eligible bundles archived in R2: 10 of 10 | done | Pilot and remaining nine archived; reruns idempotent (`session_logs/2026-12-21/n1d-04b-canonical-backfill-pilot.md`, `n1d-04c-canonical-backfill-remaining.md`) | None | Step 1.4 |
| 1 | Archive restored from R2 for real releases | Real releases restored with matching readback: 10 of 10 | done | All 14 bindings restored; readback equals live Neon or prune export (`n1d-04c-canonical-backfill-remaining-equivalence-matrix.json`) | None | Step 1.4 |
| 1 | N1a to N1d merged to `dev` | Tooling on `dev`, tests green | done | [Integration contract](../plans/2026-12-21/n1-archive-integration.md), merge `5f76457f` | None | None |
| 1 | Historical-release classification | Every retained release restored or documented | done: 27 of 27 runs, 42 of 42 bindings | [Disposition register](../plans/2026-12-20/n1d-release-disposition-register.md); CSV re-hash 52 of 52 | None | None |
| 1 | Coverage inventory | Per-game survival of predictions, results, lines, grades | in progress | Contract approved; Phase 0 and Phase 1 done; A1 offline code and source checklist done 2026-12-22 (`session_logs/2026-12-22/05-step14-a1-implementation.md`) | Read-only lake token (owner) | Provision the token, then run `--preflight` and Phase 2 |
| 1 | Game-level history ledger | Rebuildable from R2 alone | in progress: forecast, market, schedule, result and grade history in R2; outcomes on Preview and Production, not yet consumable | [Step 1.5 contract](../plans/2026-12-23/step15-game-history-ledger.md); [G3 results](../plans/2026-12-23/evidence/track-l-g3/README.md#results) | 0031 view defects (migration 0032) | Decide the [next-session plan](../plans/2026-12-24/step15-next-session-plan.md) |
| 1 | N1e weekly archiving | Workflow archives each run before finishing | not started | None | None (1.1 done) | Write contract |
| 1 | N2 supported pruning | Refuses without restore receipt | not started | None | Needs 1.2 and 1.6 | Write contract |
| 1 | Neon prune drill | Prune loses no required record | not started | None | Needs N2 | After N2 |
| 2 | Evaluation methodology contract | Approved; each amendment classified | not started | [Readiness review](../plans/2026-12-21/v6-phase-f-readiness-review.md) | Sequenced after Phase 1 is moving | Draft in planning session |
| 3 | V6 frozen forecasts | 445 of 445 preserved | done | [Provenance contract](../plans/2026-12-21/v6-provenance-identity-remediation-contract.md) | None | None |
| 3 | Served-publication evidence | 189 of 445 games verified (evidence availability only) | blocked | [Readiness review](../plans/2026-12-21/v6-phase-f-readiness-review.md) | Phase 2 reconstruction decision | Hold |
| 4 | V6 declaration | Declared under registered rules | blocked | [Readiness review](../plans/2026-12-21/v6-phase-f-readiness-review.md) | Phase 3 | Hold |
| 4 | V6 scoring | Scored once at ledger look 14 | not started | None | Declaration | Hold |
| 5 | 2027 forward registration | Registered class C evaluation | not started | None | Phase 4 | Hold |
| 6 | Close-week replay defect contract | Contract approved and fix verified | not started | [Defect note](../plans/2026-12-21/v5-close-week-replay-defect.md) | None | Write contract |

## 10. Document map

| Document | Owns |
|---|---|
| This roadmap | Ordering, phase status, next action |
| [`v6-model-specification.md`](v6-model-specification.md) | The V6 model definition |
| [`v6-roadmap.md`](v6-roadmap.md) | V6 progress log (stops at 2026-12-20) |
| [Research protocol](../plans/2026-11-12/02-offseason-research-protocol.md) and amendments | Registered research rules |
| [`record_methodology.md`](../modeling/record_methodology.md) | How the published V5 record is built and graded |
| [`weekly_runbook.md`](../ops/weekly_runbook.md) | Weekly operations |
| [`status.md`](../status.md) | Live runs, week state, scoreboard |
| [`data_architecture_blueprint.md`](data_architecture_blueprint.md) | Architecture guidance only, not ordering |
| [`decision_log.md`](../decisions/decision_log.md) | Owner decisions |
| [`v6-phase-f-readiness-review.md`](../plans/2026-12-21/v6-phase-f-readiness-review.md) | Phase F readiness findings and owner decisions D1 to D6 |
| [`offseason-2027-backlog.md`](offseason-2027-backlog.md) | Unscheduled offseason items |

Historical (do not use for ordering): [`roadmap.md`](roadmap.md), [`data-first-football-forecasting-roadmap.md`](data-first-football-forecasting-roadmap.md), [`direction-2026-11-14.md`](direction-2026-11-14.md), the E2 section of [`v6-checkpoints.md`](v6-checkpoints.md) (stale), and [`v6-roadmap.md`](v6-roadmap.md) for anything after 2026-12-20.

## 11. How to maintain

- Update dashboard rows only when an acceptance criterion changes.
- Track deliverables, not counts of documents or commits.
- Keep implementation detail in the owning contracts and link to them.
