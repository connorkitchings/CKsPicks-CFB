# Project Roadmap

Status: Authoritative strategic roadmap. Last updated 2026-12-27. Step 1.5 completed and the W2 Phase 2 [evaluation methodology](../plans/2026-12-26/v6-evaluation-methodology.md) approved, with its [feasibility audit](../plans/2026-12-26/v6-feasibility-audit.md) passed, on 2026-12-26. Amendment 25 was registered on 2026-12-27, and its [offline implementation](../plans/2026-12-27/v6-amendment-25-offline-implementation.md) was built and rehearsed on synthetic data the same day; it passed independent review and is merged into local `dev`, not pushed. The owner accepted the Decision D closeout and Assignment 05A the same day, with the documented limitations. Next deliverable: the owner's decision on the declaration (section 9).

## 1. Purpose and authority

This is the one procedural roadmap for the project, independent of which agent or person works on it. It governs ordering, phase status and the next action. It does not govern the following, which keep their own owners:

- The V6 model definition: [`v6-model-specification.md`](v6-model-specification.md).
- Research rules: the [offseason research protocol](../plans/2026-11-12/02-offseason-research-protocol.md) and its registered amendments.
- Operations: [`weekly_runbook.md`](../ops/weekly_runbook.md).
- Live state (runs, weeks, scoreboard): [`status.md`](../status.md).

Conflict rule: registered research rules win over this roadmap until a methodology contract changes them.

How sessions use this roadmap:

- Consult it first and identify the workstream and its next deliverable.
- Default to one primary planning or implementation session at a time. Finish the selected deliverable before switching workstreams unless a blocker, an urgent operational need or owner direction changes the priority. Independent workers may handle bounded tasks within that session.
- Do not create competing or redundant implementation plans. New work attaches to a row below and, where it changes pipeline, schema or Production behavior, gets its own contract in `docs/plans/`.

## 2. Owner direction

Recorded in [`../decisions/decision_log.md`](../decisions/decision_log.md).

- Permanent data foundation first (2026-12-21).
- R2 is the durable source of truth. Neon is derived serving data and may be pruned.
- Three separate forms of performance evidence are kept apart (section 4).
- Information boundaries are explicit (section 6).
- Neutral-site games are a requirement of the evaluation methodology (section 7).
- Website direction: current season first, then 2025 full football analytics with explicitly labelled reconstructed predictions, complete 2026-to-date coverage, then earlier seasons one by one (2026-12-22, [project review](project-review-2026-12-22.md)).
- Three parallel workstreams replace the strictly sequential Phase 1 to 6 ordering; Step 1.5 has a bounded definition of done (2026-12-25).

### Project priorities

When deciding where to spend time, use this order of priority.

1. Enjoy the project and learn from it.
2. Understand college football more deeply.
3. Develop better predictive models.
4. Publish useful, trustworthy analytics.
5. Keep the infrastructure reliable and affordable for one person to maintain.

### Research and development

Match the work to the question and the consequences of getting it wrong. For example, a quick comparison on development seasons can tell us whether a football idea is worth pursuing. A claim that the idea improves forecasts needs a reproducible comparison against a baseline.

| Kind of work | What it needs |
|---|---|
| Exploratory analysis | A quick, reversible investigation using permitted data. Capture what was interesting, including ideas that went nowhere. |
| Model development | Reproducible experiments and meaningful comparisons using information available at each forecast cutoff. |
| Formal model evaluation | A frozen methodology, protected evaluation data and an honest account of results and limitations. |
| Production deployment | Thorough validation, a reliable release process and a verified way to recover. |

The registered research rules, access restrictions and required approvals apply throughout.

## 3. Workstreams and dependencies

Phase and step IDs are unchanged, so existing references still resolve.

| Workstream | Contains | First deliverable |
|---|---|---|
| **W1 Data and operations** | Phase 1 (Steps 1.1 to 1.8), Phase 6 | Step 1.6 contract |
| **W2 Model research** | Phases 2 to 5 | The declaration decision |
| **W3 Website and historical product** | Step 1.5 contract stage 10 (Track W), historical analytics, reconstructed predictions | Certified historical read models (can be scoped; Step 1.5 is done) |

The workstreams are independent except for the dependencies below. Choose the next deliverable by priority when several are ready.

- W3 reads outcome data only after migration `0032` is applied and verified on the branch it reads.
- W3 shows reconstructed predictions only after a separate 2025 reconstruction methodology contract (the V6 evaluation contract does not cover it), certification and owner approval.
- The approved methodology needs no recovery of 2026 Weeks 9 to 12. The 30 sealed R2 objects identified for them ([readiness review](../plans/2026-12-21/v6-phase-f-readiness-review.md), F3) stay sealed; only the as-served evaluation would need them.
- Phase 4 needs Phases 2 and 3. Phase 5 uses Phase 4 if it exists but **must not depend on it**: the 2027 forward registration happens before any 2027 outcome either way.
- Pruning (Step 1.7) needs weekly archival (Step 1.6).

## 4. Evidence classes

Three different questions. None replaces another. [`record_methodology.md`](../modeling/record_methodology.md) already says reconstructed records are not blind forward testing.

| Class | Name | What it contains | Requirements | What it supports |
|---|---|---|---|---|
| A | Published historical record | Predictions as actually published, original lines, publication provenance | Immutable originals; results and corrections appended, never overwriting | Audit of the public record: what the site showed |
| B | Point-in-time historical model evaluation | Predictions generated only with information available at the forecast cutoff | Strict leakage controls; pinned input bytes; reproducibility via deterministic digest; equal information boundaries for every model compared | Comparative predictive ability under equivalent boundaries. NOT blind forward evidence |
| C | Prospective forward performance | Forecasts frozen and preserved before the games | Freeze records written before kickoff | The 2027 season is the clean test |

## 5. Historical reconstruction as a methodological option

An option to evaluate, not an instruction. Any use is subject to strict point-in-time availability and leakage protections.

- In principle a whole season can be rebuilt with frozen V5 and historical point-in-time data.
- The Phase F question registered in amendments 19 to 24 is "does V6 beat V5 as served", which needs exact served-forecast provenance (see the [readiness review](../plans/2026-12-21/v6-phase-f-readiness-review.md)).
- The revised question, "does V6 beat V5 on equivalent point-in-time boundaries", is the approved methodology (2026-12-26), not yet registered. It is a separate evaluation that needs no reconstruction of served releases, with its relation to the public record audited through class A.
- Amendment 24 stays preserved as registered, as do all registered rules, until a methodology contract explicitly changes them.
- "189 of 445" measures how many games have verified served-publication evidence. It is not a V6 completion percentage.

## 6. Information boundaries

These restate existing rules; they do not create new ones. Sources: `AGENTS.md`, `.agent/CONTEXT.md`, [`record_methodology.md`](../modeling/record_methodology.md) and the research protocol.

- Measurements and ratings use eligible previous-week information that was available at the cutoff.
- No current-week outcomes and no future information.
- No retrospective data corrections that were unavailable at the cutoff.
- No target-aware transformations.
- Market lines stay out of measurements, ratings, forecast generation and selection. They join after forecasting, for comparison and grading.
- Approved for the Phase F evaluation in the Phase 2 methodology: a missing line affects betting-evaluation eligibility, not raw-forecast eligibility. Today `record_methodology.md` leaves a game-target with a missing line ungraded; the proposal would not change that grading rule.

## 7. Team identity and neutral sites

Requirements, adopted in the Phase 2 methodology:

- Stable team identifiers across schedule revisions. Partly implemented: the Phase F team frame and identity-keyed outcome alignment.
- Outcome alignment independent of the administrative home/away label.
- A neutral-site symmetry test for future models.
- Evidence: [`v6-week14-parity-root-cause.md`](../plans/2026-12-21/v6-week14-parity-root-cause.md) found that the only observed reversal among the 445 games was a neutral-site championship, and that V5 has no neutral rule.

No model change is made now; V5 and the frozen V6 candidates stay as they are.

## 8. W1: Data and operations

Status values: complete, partial, outstanding.

Built and wired are different things. The release archive and the game history ledger exist and are run by manual tools ([architecture](../architecture/data_platform_2026.md#release-archive-and-game-history-ledger)); the weekly workflow neither archives releases nor writes ledger events (Step 1.6).

### Phase 1: Permanent data foundation

**Goal.** Every retained historical release and the game-level prediction history survive in R2, independent of Neon, and the weekly workflow keeps it that way.

| Step | Deliverable | Status and completion criterion |
|---|---|---|
| 1.1 | Merge N1a to N1d archive tooling into `dev` | **Done** 2026-12-21 (`5f76457f`, [integration contract](../plans/2026-12-21/n1-archive-integration.md)). Pushed since; CI pass recorded in the dashboard (not re-verified). |
| 1.2 | N1d live backfill | **Done** 2026-12-21: 10 of 10 eligible bundles archived and restored (`session_logs/2026-12-21/n1d-04c-canonical-backfill-remaining.md`). |
| 1.3 | Classify every retained historical release | **Done** 2026-12-21: [disposition register](../plans/2026-12-20/n1d-release-disposition-register.md), 27 runs and 42 bindings. |
| 1.4 | Coverage inventory | **Done** 2026-12-23: [FBS-involved report](../plans/2026-12-21/game-coverage-report-fbs-involved.md) under the [contract](../plans/2026-12-21/game-coverage-inventory.md). |
| 1.5 | Game-level history ledger | **Done** 2026-12-26: [certification](../plans/2026-12-25/evidence/step15-0032/README.md#certification-at-sequence-9-step-15-closeout), [contract](../plans/2026-12-23/step15-game-history-ledger.md). See below. |
| 1.6 | Ledger increments and weekly archival | Outstanding. See below. New contract. |
| 1.7 + 1.8 | Capacity, retention, recovery and pruning preconditions (merged) | Outstanding. See below. New contract. |

#### Step 1.5: definition of done

Met 2026-12-26: the R2 ledger (sequence 9, 102,955 events) is projected to Preview and Production, and all three certify identically with [documented limitations](../plans/2026-12-25/evidence/step15-0032/README.md#coverage-and-limitations).

Done meant all of:

1. Result and grade queries are usable: per-source and per-game results, grade audit, conflicts, and a fail-closed aggregate selection.
2. Migration `0032` is deployed and verified on Preview and Production.
3. The 140 missing 2025 schedule identities are in the ledger and both projections.
4. Coverage of the registered population is certified, with documented limitations.
5. R2 reconstruction, Preview and Production match and reconcile.
6. The serving release and serving permissions are unchanged.

Session budget: two to three sessions (aspirational, not a gate).

Not part of Step 1.5 (moved out, with prerequisites):

| Item | Where it goes | Prerequisite |
|---|---|---|
| 2015 to 2024 outcomes, one season at a time | W3 | Step 1.5 done; separate read and append approvals |
| 2015 to 2024 quote ingestion | Backlog | Size budget decision |
| 2026 Weeks 7 to 15 outcomes (446 games, held; their schedule identities are in the ledger. Not the 445-game evaluation population) | W2 releases them, W1 appends | Phase F releases the hold |
| Gap closure, 2026 datasets (gate G5), 2026 FBS-vs-FCS games, 8 CFP identities | Backlog | Separate approval per catalog write |
| Unread sources (release bundles, serving CSV export, 2026 lake outcomes, 19 lake versions) | Backlog | Own read approval; content stays `NOT_VERIFIED` |
| Reconstructed 2025 forecasts and their certification | W2 then W3 | A 2025 reconstruction methodology contract and approval |
| Website read access to `history` and publication (stage 10, gate G6) | W3 | `0032` verified; certification |
| Grade re-adjudication after a result correction | Backlog | Only if a correction ever appears |

#### Step 1.6: ledger increments and weekly archival

One generalized ledger increment path, used by both weekly and manual releases:

- The release archive is verified before activation; activation and rollback are recorded as ledger events.
- Served forecasts and their orientation are retained.
- Retries are idempotent and recoverable; an already-active candidate is reconciled before it is skipped (today `weekly_automation.py` skips it without reconciliation).
- Receipts, isolated credentials, and refusal on an unexpected ledger head or drift.
- No permanent hardcoded sequence numbers or counts: each increment names its verified base head.

This is the root fix for the `NEON_ONLY_MISSING_PREPARED` class: today the weekly workflow never calls the archive.

#### Steps 1.7 and 1.8: capacity, retention and recovery

One contract covering: measured growth and billed usage; capacity forecast and reserve; recovery objectives; a restore rehearsal; protection of active, rollback, unverified and held records; and the preconditions for any deletion. **No automated pruning.** Pruning still requires a verified archive and restore.

Dated evidence, not billed usage: after the Production outcome load all branch databases totalled 586,170,368 of 2,147,483,648 bytes. The [project review](project-review-2026-12-22.md) quotes pre-Launch growth of 75 to 90 MB per release per branch, so a 2027 season could approach that operating ceiling. Raising the ceiling is the first option to decide before 2027 Week 0 (list price then about $0.35 per GB-month, checked 2026-12-22). That decision is the owner's and is not made here.

### Phase 6: 2027 production readiness

**Goal.** The 2027 season runs end to end with no loss of history. **Status.** Partial: weekly automation, immutable freeze records and a rollback drill exist.

Outstanding:

- The close-week replay defect ([defect note](../plans/2026-12-21/v5-close-week-replay-defect.md)), a separate contract that must be fixed before 2027.
- Step 1.6 in the weekly workflow.
- Website and record consistency.
- An end-to-end preseason rehearsal.

### Repository synchronization checkpoint (completed, historical procedure)

**Outcome, recorded 2026-12-27:** the checkpoint closed at `7c176cef`, with CI recorded as passed (section 11). This is a dated record: it does not say that `dev` is synchronized today, CI was not re-verified, and it does not confirm that an off-machine bundle copy (step 4) was made. Current push rules are in `AGENTS.md` (Pushing `dev`).

Still unstarted, each needing its own approval: the `dev` to `main` release (step 9), worktree cleanup (step 10) and the private run directory review (below).

The procedure as written before it ran, when local `dev` was hundreds of commits ahead of `origin/dev`. Nothing in it is authorized by this document.

1. **Freeze.** Confirm the state of `CFB_WEEKLY_AUTOMATION_ENABLED` and that no weekly run is queued or running; pushing `dev` changes what automation executes.
2. **Preserve.** Create a Git bundle of all local branches and verify it (`git bundle verify`, then clone it and check out the references). Create one dedicated pre-synchronization preservation reference for the current `dev` tip. Do not tag every cited commit.
3. **Verify critical references.** Every release, archival and research-critical commit SHA (release code pins, the Phase F freeze and control commits, reviewed history-tool commits, Step 1.5 evidence commits, the cited infra branch) is reachable from a preserved reference and present in the bundle clone.
4. **Off-machine copy.** The bundle does not survive loss of this machine until a copy exists elsewhere. Where it goes (external drive, R2, another host) is a separate owner approval for any permanent remote write.
5. **Review the outgoing range** (about 620 files, mostly JSON evidence): secret, local-path and large-file scan; confirm repository visibility; confirm no outcome or performance values are newly published.
6. **Validate** with `make check` and `make web-e2e` on the range to be pushed.
7. **Fetch, then follow the repository rule** (`AGENTS.md`, Pushing `dev`): rebase onto `origin/dev`, re-check, push once. If `origin/dev` has diverged so that a rebase would rewrite commit SHAs that must be preserved, **stop and ask the owner** how to reconcile. No merge exception is pre-authorized.
8. **CI** green, including PostgreSQL 16.
9. **`dev` to `main`** release pull request later, under separate work, merged with a merge commit, after Preview verification of web changes.
10. **Worktree inventory** (branch, merged or not, unique files). Cleanup happens later, under separate approval. Known unmerged: the `codex/cfp-*` branches and `worktree-connorkitchings-ypp-display`.

**The checkpoint is complete** when `dev` is synchronized with `origin/dev`, critical references are recoverable, validation passes and CI is green. The `dev` to `main` release and worktree cleanup are separate work and are not prerequisites.

The three private run directories under `~/cks-private/` stay preserved until a separate retention review (hash-manifest each, compare with committed receipts and each other, copy anything unique to durable storage) and one bounded deletion approval.

## 9. W2: Model research

V5 is the operational model. Nothing in W2 changes serving behavior without a separate promotion decision.

### Phase 2: Evaluation methodology

**Status.** Complete. Methodology approved 2026-12-26; amendment 25 registered 2026-12-27.

- Approved: the [methodology contract](../plans/2026-12-26/v6-evaluation-methodology.md) (evidence classes, the equal-information question, rules, amendment map, D1 to D6, 2027 strategy). The registered [amendment 25](../plans/2026-11-12/02-offseason-research-protocol.md) supersedes its draft and governs. The [feasibility audit](../plans/2026-12-26/v6-feasibility-audit.md) found no blocker.
- The as-served evaluation of amendment 24 stays registered and blocked as written: two Week 7 games were never served. It does not govern the equal-information evaluation.
- Not needed: D1 to D5 and sealed recovery. D6 is recorded as a disclosure. The unregistered drafts numbered 25 to 28 and the 443-game mask were dropped with the registration.

**Exposures disclosed in amendment 25** (none can be undone): 2026 Weeks 0 to 6 (amendment 22); the public V5 record; the Week 15 score and cumulative V5 records in long header lines of `status.md` (readiness review), which were also in scope of the December 25 strategic review; and the December 26 full-object reads of the nine schedule pins, with only identity columns decoded ([audit](../plans/2026-12-26/v6-feasibility-audit.md#departure-from-the-bounds-remote-reads)). V6 research sessions do not open `status.md`.

### Dependency sequence

| Step | State |
|---|---|
| 1. Methodology planning | Done 2026-12-26 |
| 2. Outcome-blind feasibility and evidence audit | Done 2026-12-26 |
| 3. Decide whether sealed input recovery is necessary | Done: not necessary |
| 4. Register amendment 25 | Done 2026-12-27 |
| 5. Offline implementation and synthetic rehearsal | Implemented, reviewed and merged into local `dev` 2026-12-27 (synthetic data only) |
| 6. Declaration, including the schedule-pin read | **Next decision** (Decision E, not authorized) |
| 7. One registered evaluation (ledger look 14) | Separate scoring authorization |
| 8. Eligibility assessment and the 2027 strategy | After step 7; the 2027 registration does not wait for it |

### Phase 3: V6 evaluation dataset

**Status.** Forecasts ready; not declared. 445 frozen forecasts are preserved with fit and input manifests and the 13-entry ledger, and the audit reproduced them. The declaration depends on step 5's merge and step 6's approval.

### Phase 4: V6 evaluation

**Status.** Not started; blocked on Phase 3.

Adoption eligibility under the current rules (amendments 16 and 23, amendment 21 inoperative):

- **Blend:** conditionally eligible. It can be adopted if it receives the required confirmation **and** its registered control clears neither target. Amendment 23 discloses that the control shares half its mean with the blend and will probably clear if the blend does; that is an expectation, not a result.
- **Stack and B:** no eligible control, so results are reported and not adoptable. Changing that needs a new prospective amendment and an unseen population.

The evaluation results are unknown. V5 remains operational pending a separate promotion decision.

**Acceptance.** Scores, margins, totals, probabilities, calibration, uncertainty, stability and a separate market evaluation, with registered tests distinguished from exploratory ones and limitations stated.

### Phase 5: 2027 model strategy

Choose production and shadow candidates and register the class C forward evaluation before any 2027 outcome. It must be workable whether or not Phase 4 has produced an adoptable candidate.

## 10. W3: Website and historical product

**Status.** Not started beyond the approved direction. Priorities, in order:

1. 2025 football analytics.
2. Explicitly labelled reconstructed 2025 predictions (needs a 2025 reconstruction methodology contract, certification and approval).
3. 2026 to date, under the research holds.
4. Earlier seasons, one by one.

Rules: the official public record stays separate from reconstructed results; reads go through certified, season-scoped read models; no model is trained on the season it is shown predicting; legacy 2025 predictions are not eligible by default.

## 11. Progress dashboard

| Workstream | Deliverable | Status | Blocker | Next action |
|---|---|---|---|---|
| W1 | Repository synchronization checkpoint | done (`7c176cef`, CI passed) | None | None |
| W1 | Steps 1.1 to 1.4 | done | None | None |
| W1 | Step 1.5 offline package (`0032`, identity tooling, certification) | done (`103db63d`, PostgreSQL 16 CI passed 2026-12-26) | None | [Contract](../plans/2026-12-25/step15-migration-0032.md) |
| W1 | Step 1.5 live stages (Preview, Production, identity reads, manifest 9) | done (sequence 9 certified identically from R2, Preview and Production, 2026-12-26) | None | [Certification](../plans/2026-12-25/evidence/step15-0032/README.md#certification-at-sequence-9-step-15-closeout) |
| W1 | Step 1.6 increments and weekly archival | not started | None | Write contract |
| W1 | Steps 1.7 + 1.8 capacity and recovery | not started | Step 1.6 for any deletion | Write contract; Neon ceiling decision |
| W1 | Close-week replay defect | not started | None | Write contract before 2027 |
| W2 | Methodology and feasibility audit | done 2026-12-26 ([contract](../plans/2026-12-26/v6-evaluation-methodology.md), [audit](../plans/2026-12-26/v6-feasibility-audit.md)) | None | None |
| W2 | Register amendment 25 | done 2026-12-27 ([amendment](../plans/2026-11-12/02-offseason-research-protocol.md)) | None | None |
| W2 | Offline implementation | reviewed and merged into local `dev`, not pushed ([contract](../plans/2026-12-27/v6-amendment-25-offline-implementation.md)) | None (closeout accepted 2026-12-27 with documented limitations) | Decision E (declaration), not authorized |
| W2 | V6 declaration | not started | Separate approval, including the schedule-pin read | Hold |
| W2 | V6 scoring | not started | Declaration; separate authorization | Hold |
| W2 | 2027 forward registration | not started | None hard; before any 2027 outcome | Draft with Phase 5 |
| W3 | Certified historical read models | not started | None (Step 1.5 done) | Scope contract |

## 12. Workflow

- One contract per deliverable; changes go in as amendments to it.
- Group offline work; review at integration boundaries; run full validation once, at completion.
- Consolidate approval requests into packages.
- Explicit owner authority is still required for Production changes, permanent remote writes, holdout access, methodology changes, destructive operations, publication, promotion and pushes.

## 13. Document map

| Document | Owns |
|---|---|
| This roadmap | Ordering, status, next action |
| [`v6-model-specification.md`](v6-model-specification.md) | The V6 model definition |
| [`v6-roadmap.md`](v6-roadmap.md) | V6 progress log (stops at 2026-12-20) |
| [Research protocol](../plans/2026-11-12/02-offseason-research-protocol.md) and amendments | Registered research rules |
| [`record_methodology.md`](../modeling/record_methodology.md) | How the published V5 record is built and graded |
| [`weekly_runbook.md`](../ops/weekly_runbook.md) | Weekly operations |
| [`status.md`](../status.md) | Live runs, week state, scoreboard |
| [`data_architecture_blueprint.md`](data_architecture_blueprint.md) | Architecture guidance only, not ordering |
| [`decision_log.md`](../decisions/decision_log.md) | Owner decisions |
| [`v6-phase-f-readiness-review.md`](../plans/2026-12-21/v6-phase-f-readiness-review.md) | Phase F findings and decisions D1 to D6 |
| [`offseason-2027-backlog.md`](offseason-2027-backlog.md) | Unscheduled items |

Historical (do not use for ordering): [`roadmap.md`](roadmap.md), [`data-first-football-forecasting-roadmap.md`](data-first-football-forecasting-roadmap.md), [`direction-2026-11-14.md`](direction-2026-11-14.md), the E2 section of [`v6-checkpoints.md`](v6-checkpoints.md), and [`v6-roadmap.md`](v6-roadmap.md) for anything after 2026-12-20.

Update dashboard rows only when an acceptance criterion changes. Keep implementation detail in the owning contracts.
