# Step 1.5 game history ledger contract

- **Status:** Implemented (Step 1.5 closed 2026-12-26, [certification](../2026-12-25/evidence/step15-0032/README.md#certification-at-sequence-9-step-15-closeout); Track W moved to roadmap workstream W3; approved revision 3). Track P accepted (P1 to P5 done 2026-12-23); **Track L complete** (Production projection loaded and verified under G3, 2026-12-24, [evidence](evidence/track-l-g3/README.md#results)); Track O outcomes are in the R2 ledger (G4b) and on Preview (2026-12-24, [evidence](../2026-12-24/evidence/track-o-preview/README.md)), and on Production (2026-12-24, [evidence](../2026-12-24/evidence/track-o-production/README.md)); Track W not started. Definition of done and query semantics: amendment A12. Baseline local `dev` `8b39dfaf`. Roadmap Phase 1, Step 1.5. Depends on Steps 1.3 and 1.4 (done); feeds Steps 1.6, 1.7, 1.8 and Phase 2.
- **Owner decisions O1 to O4 (earlier sessions) stand:**
  - O1: the website is data-ready and gated.
  - O2: legacy 2025 forecasts are preserved and archival-only.
  - O3: the owner adds an Indefinite Bucket Lock on `archives/game-history/v1/` before the first write there.
  - O4: 2026 stays `universe_incomplete`; CFP identities are kept on overlap; regular season and postseason are reported separately; `cfp-2026.json` is read only through the allowlist.
- **Architecture:** R2 is the authoritative append-only event log. Neon `history.*` is a rebuildable projection. There is one writer. Archive before projection. Game-level history is exempt from pruning. Storing is not evaluation.

## 1. Evidence classification

Each forecast carries two independent axes, taken from the Step 1.4 inventory ([report](../2026-12-21/game-coverage-report.md)):

- **Publication evidence:** class A, 775 `ORIGINAL_PUBLISHED` forecasts in 2026.
- **Reproducibility:** 56 `ORIGINAL_PUBLISHED`, 719 `VERIFIED_EQUIVALENT_COPY`, 7,377 `NOT_VERIFIED`.

The figures 56 and 775 describe different axes and are never compared as one coverage rate. Flag B (0 games) and flag C (0 games) are reported separately. Each attestation carries `axis`, `status`, locator and digest. Statuses are never upgraded or merged. The 2025 legacy forecasts are `RECONSTRUCTED`, have no publication evidence and are not displayed.

## 2. Tracks

P (legacy forecast preservation, outcome-blind, standalone) then L (ledger and Neon projection, outcome-blind) then O (outcome-bearing, after G4) then W (certification and website).

## 3. Track P

- **P1 discovery (read-only Neon).**
  - Classify columns from `information_schema` against an allowlist. If `predictions` holds an outcome-bearing column, stop and ask the owner.
  - Never read `prediction_grades` or `game_results`.
  - Reconcile four counts separately: unique games, forecast runs (`run_id` and model identity), targets per forecast, and physical source rows per table.
  - Every applicable forecast version is preserved, including several runs for one game. Nothing is deduplicated.
  - Confirm or refute the inferred run groups: `v4-locked-test-replay-20260909b`, and `TW-V2-2025` with 714 `fbs_fbs` plus 32 `fbs_fcs`. A mismatch stops the track.
- **P2 export tool, offline** (`scripts/ops/legacy_forecast_preservation.py`). It reuses the create-only pattern and fake-R2 tests of `src/cks_picks_cfb/season/archive/actions_artifacts.py`, `r2_store.py` and `serving_exports.py`.
  - One `REPEATABLE READ` read-only transaction with `default_transaction_read_only`.
  - Postgres text `COPY` output with a fixed column order, stored unmodified at `sources/legacy-neon-forecasts/blobs/sha256/<digest>`.
  - A metadata blob (DDL, server version, queries, the four counts) and a manifest of per-table digests.
  - Deterministic output; secret and path scan before storage.
- **P3 dry run** into the scratchpad: two byte-identical runs, Neon size and counters unchanged.
- **G1 (owner):** lock rule and preservation write. Stop here until approved.
- **P4 live write:** sentinel, lock probe returns `locked`, write. Then an independent stdlib-only verifier checks read scope, digests, the four counts, restore into disposable PostgreSQL, a read-only Neon re-query and an idempotent rerun. Bucket snapshots must differ by exactly the intended keys.
- **P5 evidence commit.** Track P is accepted on its own.

## 4. Identity, attestations, corrections

- `forecast_key` = SHA-256(season, `game_id`, target, `model_id`, `model_version`, `run_ref`). `content_digest` is taken over canonical source-precision strings. `forecast_id` = SHA-256(`forecast_key`, `content_digest`). One `forecast_recorded` event per `forecast_id`; each locator is a `source_attestation`.
- Same key with different content is a `CONFLICT`: both are kept and none is current. Forecast values are never corrected, only provenance and metadata.
- Corrections (identity, market, result, grade) use one `supersedes` reference with closed reason codes. The target sits at an earlier ledger position with the same logical key and type. The chain is linear: a second correction must target the head. Unresolved divergent sources produce a `conflict`. Replay is independent of batching.

## 5. Manifest, finalization and write safety

Write order: content-addressed segments, then `manifests/<seq:08d>.json` (previous finalized manifest SHA-256, segment digests and sizes), then one finalization record.

- **Single finalization record per sequence.** `manifests/<seq:08d>.final.json` declares either `COMMITTED` (with the manifest SHA-256) or `ABANDONED` (with a closed reason code). Both decisions compete for the same object key, and creation is conditional (create-only, e.g. `If-None-Match: *`). Exactly one decision can exist per sequence; the loser of the race re-reads, sees the winner and aborts.
- **Readers accept only that exclusive decision.** A manifest without a `COMMITTED` finalization is uncommitted and ignored. A sequence with an `ABANDONED` finalization is skipped, and no manifest content at that sequence is ever valid. A manifest at sequence N+1 requires a `COMMITTED` finalization at the last non-abandoned sequence and a `prev` equal to that manifest's digest. Gaps are valid only where the finalization is `ABANDONED`.
- **Recovery** of an unfinalized sequence N is allowed only when N is the immediate successor of the verified head and no finalization exists above it. Recovery attempts `COMMITTED` if manifest N verifies completely, otherwise `ABANDONED`. A stalled writer's later attempt to finalize loses cleanly because the key already exists.
- **Verified conditional creation is mandatory** for both the manifest and the finalization record. If atomic creation cannot be established against real R2, stop before any live ledger write. There is no operational single-writer fallback.
- **Real R2 probe authorization.** Any real R2 conditional-write probe is a live write and requires authorization within its applicable write gate: for `archives/game-history/v1/` that is G2, run in the live preflight under a scratch key of the locked prefix. Stage 1 proves the behavior only against the fake R2 and never touches real R2.
- Orphan segments are ignored, reused on retry and reported each run. Different content at one sequence is a fork: stop.
- **Projection:** Neon loads only the longest contiguous verified chain, re-verified from genesis, one transaction per manifest. The Neon head must be an ancestor of the R2 head. Reconcile reports drift and never repairs.

## 6. Authorization boundaries

- Tracks P and L are outcome-blind. They bundle `predictions` and `schedule` frames only, column-projected, and never read `prediction_grades`, `game_results` or `game_outcomes`. One choke point enforces the allowlist and held keys (Weeks 9 to 12 R2 objects, Production `season_release_history`), reusing the `ForbiddenReadError` pattern of `scripts/research/phase_f_served_parity.py`, with tests.
- **G4 is split.** G4a authorizes outcome reading (named sources and columns, storage only, no metric, research holds intact) into scratchpad dry runs. G4b authorizes writing outcome events to R2. Production load of outcome events stays under G3 and needs explicit mention there. Each is a separate owner approval.
- **Catalog mutations:** any write to the lake catalog or the Neon release catalog requires explicit owner approval. G5 covers only the 2026 `fbs_involved_games` dataset; every other catalog change is its own gate.
- The writer computes no accuracy, ATS or residual. Grades are stored only as published.

## 7. Query semantics

- `history.forecast`: per `forecast_id`, with season, `season_type`, model, version, `run_ref`, cutoff, both axes, flags and `displayable`.
- `history.forecast_attestation`; `history.market_snapshot`.
- `history.market_at(game, target, policy, cutoff)`: one named policy.
- `history.result`: latest non-superseded, with chain and conflicts.
- `history.grade` and `history.grades_for(method)`: keyed by forecast, result event, method and benchmark reference.
- `history.coverage_matrix`: axes separate, regular season and postseason separate.
- Every function takes an optional manifest-sequence as-of.
- No generic latest view merges forecasts or methods. `history.event` is append-only; the pipeline role has `SELECT, INSERT` only.

## 8. Market history

- **Exact snapshots are mandatory** for every market quote used by a published forecast or grade: provider, quote identity (source row key or quote id), capture and fetch time, line values in source precision, line tag, and **benchmark lineage** (which forecast or grade used it, under which policy, and the source dataset digest). They are stored as `market_snapshot_recorded` events linked from the forecast and grade.
- Per-game and per-policy summaries and dataset digest references may supplement this evidence for the wider 2015-2024 quote history, subject to the Stage 1b measurements. They never replace the exact snapshots.

## 9. Recovery scope

- The ledger records verbatim dated `catalog_snapshot` and `activation_snapshot` events (tables confirmed from `contracts/schema.sql`; `season_releases` is known). Held reads remain `NOT_VERIFIED, held`.
- **Release disposition.** Every release identity found in the catalog or an activation pointer gets an explicit disposition: `bundled` (full archived release bundle present), `metadata_only` (catalog row and pointer preserved, no bundle) or `irrecoverable` (neither bundle nor source recoverable, reason recorded). Known metadata-only and irrecoverable releases are listed with their reasons. A missing bundle is acceptable only with a recorded disposition; the drill does not require a full bundle for every historical pointer.
- **Restore validation.** The drill restores the catalog and activation snapshots into disposable PostgreSQL (`src/cks_picks_cfb/season/archive/pg_disposable.py`), checks digests and row counts, checks key and referential integrity, and confirms every activation pointer and catalog row resolves to a release with a disposition. Every archived release bundle must be accounted for by a catalog row or the exact A5 exception rule.
- **Guaranteed from R2 alone plus git migrations:** `history.*` equal in counts and hashes; legacy rows restorable; catalog and activation state restorable as dated evidence with validated relationships and dispositions; deterministic rebuild; timed drill.
- **Outside the boundary:** live serving tables and projections; live `game_results` and `system_stats` until Track O; writes after the last committed manifest; Neon roles and grants (in git); Neon branches and point-in-time history; bucket configuration and lock rules (owner-managed, dated snapshot as evidence); secrets; lake datasets (digest references only); Actions artifact contents; held sources.

## 10. Website scope

The long-term goal is full 2025 and 2026 analytics, including independently certified reconstructed forecasts. Legacy forecasts stay archival-only unless a separate methodology contract establishes eligibility. `reconstruction_certification` events record the method contract, input digests, certifier and result; new reconstructions get new `forecast_key`s. G6 makes 2026 analytics and 2025 results and analytics publishable. 2025 forecasts appear only after a methodology contract, certification and owner approval.

## 11. Storage validation

Stage 1b measures canonical bytes per event type, gzip ratio, attestations per forecast, exact market snapshots per published forecast and grade, and Neon size (`pg_total_relation_size`) on the disposable database, from real structures without outcomes. The first-draft size estimate is withdrawn. The writer enforces an owner-set size budget, set at G2. Indefinite retention of `history.*` is proposed only after the measurement is accepted.

## 12. Stages and gates

| Stage | Content | Gate |
|---|---|---|
| 0 | Persist contract and planning log | done by the planning session |
| P1-P3 | Discovery, export tool, dry run | read-only |
| P4-P5 | Live preservation write and verification | G1 |
| 1 | Ledger core offline, finalization protocol and concurrent recovery versus abandonment tests against the fake R2 | none (no real R2 access) |
| 1b | Storage measurement | feeds G2 |
| 2 | Neon `history` schema and disposable rebuild (migration after 0030) | none |
| 3 | Outcome-blind adapters incl. exact market snapshots, catalog snapshots and release dispositions | none |
| 4 | Read-only live dry run, reconciled with section 1 and the Track P counts | none |
| 5 | Live ledger write, preceded by the real R2 conditional-create probe on a scratch key | G2 (size budget, verified conditional create, probe authorization) |
| 6 | Preview load, R2-only rebuild and catalog restore drill | G3 (Production migration and load) |
| 7 | Track O | G4a read, G4b R2 write, G3 for Production |
| 8 | Gap closure | G5 (2026 dataset); other catalog writes each gated |
| 9 | Coverage certification report | none |
| 10 | Website | G6 |

Task split: A = Track P (next session); B = Stages 1 to 6; C = Stages 7 to 9; D = Stage 10.

## 13. Scope, risks, validation

- **Excluded:** evaluation and metrics, the Step 1.6 workflow, pruning, methodology edits, held Phase F sources, ZIP inspection, V5 and V6, Production outside G3 and G6, pushes.
- **Risks:** schema permanence (versioned types, small first segment); wrong legacy identity (stop); held leakage and outcome contamination (choke point); orphans; conditional-create unavailability (stop).
- **Validation:** `uv run pytest tests/test_season_history*.py tests/test_season_archive*.py tests/test_credential_scope.py -q`.
- **Negative tests:** tamper, broken chain, uncommitted manifest, collision, concurrent recovery versus abandonment of one sequence (exactly one finalization wins, the loser aborts, readers see one decision), manifest content at an abandoned sequence, `UPDATE` or `DELETE`, wrong prefix, held key, outcome column, conflict, cycle, double supersession, secret.
- **Also:** R2-only rebuild equality twice; catalog restore integrity including release dispositions; `make check`, `uv run mkdocs build --strict`, `git diff --check`, secret and `/Users/` scan.

## Amendments

### A1 (2026-12-23, owner, Track P scope)

- **Rows:** `prediction_runs` and `predictions` are exported in full, for every season and run. P1 reports every run group. The third 2025 group, `week0-2026-v4-strict-20260818-r2` (761 FBS-vs-FBS 2025 games in the Step 1.4 inventory), and the 2026 Neon runs are expected and are not a stop condition. A count mismatch on the two named groups still stops.
- **Branch:** Production Neon only.
- **Tables:** `prediction_runs` and `predictions` in full, plus `games` projected to identity and flat-forecast columns (no market lines). Market lineage tables are left for Track L (section 8).
- **Determinism:** the transaction snapshot id and all timestamps live only in a separate local execution receipt, never in a blob, the metadata or the manifest.
- **Scanning:** the secret and local-path scan covers every COPY blob, the metadata and the manifest before any write is authorized. Nested JSONB values are validated against the approved field policy.
- **Restore verification:** restored rows must reproduce the original COPY digests and all four independent counts; matching row counts alone is insufficient.
- **Session log:** `session_logs/2026-12-23/07-step15-track-p.md`.

### A2 (2026-12-23, owner, G1 and Track P closure)

- G1 granted: Indefinite Bucket Lock confirmed on `archives/game-history/v1/`; P4 and P5 authorized. Export `legacy-neon-forecasts-d7f291aa5816be0a` is preserved, verified, restored and rerun idempotently ([evidence](evidence/track-p-live/README.md)).
- Documented limits: the `TW-V2-2025` 714 + 32 split was not checked (only the 746 total). The 2025 legacy forecasts and the 2026 `week0-2026-v4-strict-20260818-r2` rows have point forecasts but no standard deviations; missing uncertainty estimates are not missing point forecasts.
- Local copy: `artifacts/backups/legacy-neon-forecasts/legacy-neon-forecasts-d7f291aa5816be0a/` (gitignored, read-only).

### A3 (2026-12-23, owner, Track L scope and refinements)

- **Neon reads for adapters (Production, read-only, column-projected):** `season_release_market_quotes`, `season_release_market_snapshots`, `season_release_market_snapshot_quotes`, `season_release_prediction_market_selections`, `season_release_predictions`, `season_releases`, `season_release_policies`, `ops.activation_history`, and the legacy `market_quotes`, `market_snapshots`, `market_snapshot_quotes`, `prediction_market_selections`. Never read: `prediction_grades`, `season_release_prediction_grades`, `game_results`, `season_release_game_results`, `game_outcomes`, `season_release_history` (stays `NOT_VERIFIED, held`). Grade-to-market links wait for Track O.
- **2015-2024 lake quote history:** measured only (counts and bytes from catalog and lake metadata). No events are written; ingestion is a later decision after G2 sets the budget.
- **Canonical forecast identity:** the same underlying forecast seen in several release bundles or legacy sources is one logical forecast when its run identity is unchanged; a different release locator is a new `source_attestation`, never a duplicate `forecast_recorded`.
- **Projection integrity:** concurrent Neon loads are serialized (advisory lock) and the recorded head is validated inside the loading transaction; the supported loader enforces archive-before-projection.
- **Determinism:** wall-clock export and snapshot timestamps live only in execution receipts, outside canonical event identities; the two dry runs compare deterministic ledger content.
- **Outcome isolation:** column projection applies to serving-row CSV exports and every other outcome-bearing source. No outcomes or grades enter Track L.
- **Storage budget:** measurements include source blobs, event segments, manifests, attestations, indexes and potential orphan accumulation. Reconciliation uses the latest corrected inventory and keeps game counts distinct from forecast-event counts.
- **Stop at G2:** no live ledger write and no real conditional-create probe in this session.

### A4 (2026-12-23, owner, Track L remediation before any permanent ledger write)

- **Reads authorized:** column-projected Production `prospective_week_records` (`run_id`, `week`, `freeze_receipt_uri`, `freeze_receipt_sha256`, `frozen_at`, `first_kickoff_utc`, `decision_ref`); value columns of Production `season_release_predictions` (`predicted_spread`, `predicted_total`, both standard deviations); the preserved serving-export market CSVs (outcome files never opened). All through `HistoryReadPolicy`. Preview is not read.
- **Lake reads:** the registered `fbs_involved_games` identity datasets under a new `lake-read` credential scope (lake token only; no Neon, no archive credentials). Dataset refs come from a Neon stage reading only `catalog.dataset_versions` (`dataset`, `version_id`, `uri`, `content_sha`, `state`, `as_of`). Neon and lake credentials never share a process.
- **Population:** reconciliation target is the latest corrected Step 1.4 section ("Remaining issues resolved, third run"): 9,719 games = 8,567 `fbs_fbs` + 1,144 `fbs_fcs` + 8 `cfp_2026`. The 775 classified 2026 games are `fbs_fbs` from bundle classification, stay `NOT_VERIFIED` (`catalog_ref_unresolvable`); CFP pins stay `cfp_2026_pins_not_verified`. The `unresolved` override is removed.
- **Evidence rules (owner corrections):**
  1. Presence in Production does not establish public activation. `ORIGINAL_PUBLISHED` is assigned only after release publication provenance (activation history and release state) is verified; otherwise the forecast is recorded without a publication attestation or with a not-verified one.
  2. A `prospective_week_records` row with a receipt digest does not establish receipt verification. The recorded attestation is preserved as recorded, with its actual evidence type and status (receipt not fetched, digest not checked). `legacy_attestation_not_receipt` is applied only where the row itself shows that condition, never to every receipt, and unverified receipt evidence is never promoted. The `evidence_class = live` inference is removed.
  3. Preview is not read. Preview-only evidence stays `NOT_VERIFIED` (uninspected). `irrecoverable` requires positive supporting evidence (for example a catalog or export manifest record that the artifact was pruned and is absent).
  4. Market lineage resolves against the exact forecast identity, source release and market snapshot. Where several conflicting forecasts share a run, game and target, the link stays unresolved with its cause counted; no forecast is chosen arbitrarily.
  5. Audit history: the original dry-run evidence (`evidence/track-l-dry-run/`) is preserved and marked superseded finding by finding; the remediated run is saved separately in `evidence/track-l-dry-run-remediated/`.
- **Budget:** 128 MiB provisionally approved; final at G2. Stop at G2: no permanent ledger write, no real R2 probe.

### A8 (2026-12-24, owner, G4a approval; offline code and one read-only dry run)

The owner approved G4a as requested at `020efa99`, with the amendments below. Where this entry and the [Track O plan](../2026-12-24/step15-track-o-outcomes.md) differ, this entry governs.

- **Population:** all 934 registered 2025 games, and the 329 FBS-vs-FBS 2026 games of Weeks 0 to 6, as a committed explicit ID list. All 446 scheduled 2026 games of Weeks 7 to 15 and every Phase F hold stay unread; the 8 CFP identities are excluded. The list reconciles the 794-game 2025 subset against the ledger, all 934 against the Step 1.4 inventory, and all 775 regular-season 2026 games against both.
- **Filtering:** every Neon outcome query restricts season and game identity to the list inside SQL.
- **2025 lake object:** opened only with independent pre-cutoff provenance and only after its raw digest matches the pin; the local commit date alone is not enough. No 2026 lake outcome object, release bundle or serving CSV export is opened.
- **Uncertainty:** skipped or unverified sources leave coverage `NOT_VERIFIED`. Absence in the sources read is never reported as a missing result or grade.
- **Reconstruction backlog:** the 140 games without 2025 forecasts are broken out with the evidence a future reconstruction would need. Planning only.
- **Migration 0032:** a draft outside `contracts/migrations/`. Whether it is needed is open until the disposable projection shows whether 0031 is insufficient.
- **Not authorized:** R2 writes, remote database writes or migrations, catalog or website changes, evaluation metrics, recomputed grades, generated forecasts, held outcomes, a push. Work stops at the G4b approval package.

**A8 result (2026-12-24).** Implemented, reviewed and run from `c78b37b5`. Two passes were byte-identical and Production was unchanged: 2,386 result and 8,862 grade events proposed, no conflicts or corrections, ledger 64,504,174 to 74,802,195 bytes if appended. [Evidence](../2026-12-24/evidence/track-o-g4a/README.md). Stopped at the [G4b request](../2026-12-24/step15-track-o-g4b-request.md).

### A9 (2026-12-24, owner, G4b approval; R2 ledger append)

The owner approved appending the seven objects and SHA-256 digests in the [G4b request](../2026-12-24/step15-track-o-g4b-request.md) at `31cd686a`: 2,386 `result_recorded` and 8,862 `grade_recorded` events, sequence 6 to 8, ledger size 74,802,195 bytes.

- **Binding:** the append command is bound to the approved keys, sizes, digests, both heads and the event stream, and uses only the retained G4a material. No outcome source is read again.
- **Writes:** create-only, one finalization per sequence, no request that writes to any other key and no new probe object. Lock protection is confirmed on each approved object after it is created; conditional creation rests on the G2 proof.
- **Recovery:** resume only from an exact verified prefix of the approved write order. Stop on an unexpected object, a competing writer, divergent content or a required abandonment.
- **Not authorized:** Neon writes, new outcome reads, held data, catalog or website changes, forecast generation, evaluation, a push. Migration 0032 stays a draft.
- **Scratch:** the G4a private directory is deleted only after independent verification and recovery succeed.

**Result (2026-12-24).** Appended from reviewed commit `1ca0a3db`. Head sequence 8 (`b2b88fd9…1dac`), 102,815 events, 74,802,195 bytes, 39 ledger objects. Exactly the seven approved keys were added; the rerun sent no write request; a rebuild from the downloaded ledger matched and added nothing on a repeat load ([evidence](../2026-12-24/evidence/track-o-g4b/README.md)). Neon still holds sequence 6 on both branches. The [next request](../2026-12-24/step15-track-o-preview-request.md) covers the Preview load.

### A10 (2026-12-24, owner, Track O Preview projection)

The owner approved the [Preview request](../2026-12-24/step15-track-o-preview-request.md) at `3803aad4`: update the Preview tooling, verify the R2 ledger read only, and load sequences 7 and 8 into Preview only. Not authorized: Production connections, R2 writes, new outcome reads, migrations (0032 stays a draft), catalog or website changes, evaluation, pushes. The 0031 view defects block downstream use of outcome data. The private G4b directory is retained until Production is verified.

**Result.** Loaded from reviewed commit `2b9a95c1`: 11,248 events, 102,815 total, head 8 and content hash equal to the G4b values, repeat load zero, serving metadata unchanged, growth 15,581,184 bytes ([evidence](../2026-12-24/evidence/track-o-preview/README.md)). The private target receipt from the sequence-6 load no longer existed, so Preview identity rested on the role, the committed serving digest and the Keychain entry. Next gate: [Production G3](../2026-12-24/step15-track-o-production-request.md).

### A11 (2026-12-24, owner, Track O Production projection, G3)

The owner approved the [Production request](../2026-12-24/step15-track-o-production-request.md) at `195f32ec`: resolve Preview identity first, fix all four Preview review findings, review and `make check`, load sequences 7 and 8 as `cks_prod_pipeline`, verify, check public health and keep consumers blocked. Added conditions: an independent Neon console confirmation of the Preview target before the load, a permanent Preview target guard, a weekly-run recheck immediately before the write and individual stage receipts. Not authorized: migrations, an owner connection, R2 writes, new outcome reads, held data, catalog or website changes, evaluation, a push.

**Result.** Loaded from reviewed commit `6eb6dc54`: 11,248 events, 102,815 total, head 8 and content hash equal to the G4b values, repeat load zero, serving metadata and public health unchanged, growth 15,581,184 bytes ([evidence](../2026-12-24/evidence/track-o-production/README.md)). Migration 0032 stays a draft and outcome consumers stay blocked. Next: [next-session plan](../2026-12-24/step15-next-session-plan.md).

## Handoff

Track P is complete. Track L Stages 1 to 4 are done, remediated under A4 and stopped at G2. The first dry run is kept as audit history and marked superseded ([original](evidence/track-l-dry-run/README.md)); the remediated run is in [evidence/track-l-dry-run-remediated](evidence/track-l-dry-run-remediated/README.md).

- **A4 addendum (owner, this session):** Production `catalog.dataset_versions` registers no `fbs_involved_games` dataset, so the owner authorized a six-column read of the 10 Preview rows of that dataset only (no other Preview table).
- **Result:** per-game set equality holds for 2026 publication (775), 2026 and 2025 forecast games (775, 794), the emitted schedule (1,577 games, no population or season type mismatch) and Track P (272 runs, 3,632 rows, 1,177 games). All 24,041 market links resolve. Residual: 56 games the Step 1.4 inventory marks reproducibility `ORIGINAL_PUBLISHED` are recorded as unverified freeze attestations (receipt not fetched, row blocker `legacy_attestation_not_receipt`); this is deliberate.
- **G2 asks the owner for:** the size budget (the provisional 128 MiB no longer covers the plan: about 154 MB needed, 160 MiB suggested), verified conditional create (proven against the fake R2 only) and authorization of the real R2 probe on a scratch key of the locked prefix. Open: 2015-2024 quote ingestion undecided; the 3 `publication_evidence_absent` catalog rows; Preview-only evidence stays `NOT_VERIFIED` until a decision to inspect it. Stage 5 onward waits.


### A5 (2026-12-24, owner, Track L Stages 5 and 6)

The owner approved the 160 MiB (167,772,160 byte) ledger limit, the A3 and A4 repeat reads including the ten Preview population refs, the Stage 5 create-only ledger write after successful preflight, and the Stage 6 Preview migration 0031 and history load. Production remains gated at G3.

- **G2 conditional creation.** The owner approved one synthetic object in a fresh unlocked `rehearsal/n1b/` namespace. The same archive credentials and endpoint must return exact HTTP 412 `PreconditionFailed` with identical independent readback. The designated locked ledger scratch key separately requires HTTP 409 `ObjectLockedByBucketPolicy` and identical readback. Prior locked tests returned 409 even without the conditional header. Both objects are retained. Ambiguous errors stop the write.
- **Recovery.** Restore the exact dated, allowlisted catalog and activation projections into disposable evidence tables. Retain the distinct disposition record. The owner approved the nine [pinned bundle-only exceptions](evidence/track-l-g2/bundle-exceptions.json) with no catalog row. Each needs a verified registration, matching run, bundle ID and manifest digest, and a unique `bundled/catalog_row_missing_for_bundle` disposition. Fail on extra, missing or ambiguous exceptions. Check every pointer and row, including the 45 legacy run identities, against the archived evidence. Preserve the three `publication_evidence_absent` dispositions as unverified. Excluded fields such as `projection_checks` are outside the restore scope.
- **Implementation log** `session_logs/2026-12-24/01-step15-track-l-g2.md`.


### Stage 5 closure and initial Stage 6 preflight

The [G2 evidence](evidence/track-l-g2/README.md) supersedes the earlier stopping point. All 32 ledger objects and both probe objects were verified. The current head is sequence 6. Two independent R2-only restores matched the approved event hash, legacy counts and dated catalog evidence. The Preview migration failed on schema creation and rolled back. The verified Preview migrator lacks database CREATE. The proposed owner action is to provision an empty Preview history schema owned by the migrator. The guarded CLI verifies the schema and applies the remaining 0031 statements under the original checksum. Resume at Preview migration preflight after confirmation, then load and reconcile the verified projection. G3 awaits the completed Preview proof.


### Stage 6 closure (2026-12-24)

The owner provisioned the empty Preview schema. Migration 0031 and the six-manifest load succeeded. An independent readback matched all 91,567 events and the verified R2 head. A repeat load added zero rows. The [Preview evidence and proposed Production procedure](evidence/track-l-g2/README.md#stage-6-and-g3-decision) support the next owner decision. Stop at G3 for Production migration and load approval. The contract remains In Progress.

### A6 (2026-12-24, owner, G3 readiness; offline only)

The owner approved offline readiness, independent review, Track O planning and the G3 package. No live connection, remote write or push.

- **Identity:** the Production target digest is pinned from independent local configuration, never derived from the connection under test. An active-release match is extra evidence only.
- **Migration and recovery:** initial deployment requires no `history` schema. An existing schema is accepted only when 0031 is recorded with the pinned checksum and every ownership, structural and privilege check passes. Partial projections resume.
- **Capacity:** the free-space threshold is an operating margin; unknown capacity is not unlimited.
- **Approval boundaries:** G3 and G4a are separate. G4a is a later proposal.
- **Deliverables:** [G3 package](evidence/track-l-g3/README.md) and draft [Track O plan](../2026-12-24/step15-track-o-outcomes.md).

### A7 (2026-12-24, owner, G3 approval and Track L closure)

The owner approved G3 as documented at `a46cd53c`, including the 2,147,483,648 byte operating ceiling, and verified the Production target digest against the Neon console. Each receipt was preserved before a command was repeated.

- **Result:** migration 0031 applied, 91,567 events loaded and independently verified, repeat load added zero, serving digest and active release unchanged. Database 445,440,000 to 547,102,720 bytes. [Evidence](evidence/track-l-g3/README.md#results).
- **Track L is complete.** Carried limitations: 56 freeze attestations `NOT_VERIFIED`, 2026 population coverage incomplete, 8 CFP identities unverified, 3 catalog records without publication evidence, 9 bundle-only exceptions, Preview-only evidence `NOT_VERIFIED`, 2015 to 2024 quote ingestion undecided.
- **Not authorized:** outcome reads. The [G4a request](../2026-12-24/step15-track-o-g4a-request.md) proposes holding all of 2026 Weeks 7 to 15.

### A12 (2026-12-25, owner, roadmap realignment; documentation only)

- **Definition of done** replaces the open-ended remainder of section 12: usable result and grade queries; `0032` deployed and verified on Preview and Production; the 140 missing 2025 schedule identities; certification of the registered population with documented limitations; matching R2, Preview and Production; serving release and permissions unchanged. Excluded work and its prerequisites are listed in the [roadmap](../../planning/project-roadmap.md) (section 8).
- **Query objects (section 7):** `history.result`, `history.grade` and `history.grades_for` are replaced by the objects in the [Draft 0032 contract](../2026-12-25/step15-migration-0032.md). There is no `grades_for` equivalent that can be aggregated by method alone; aggregates need an explicit selection and fail closed.
- **Corrections (section 4):** a correction applies to the chain from the first original of a key and covers identical copies; a conflicted key cannot be corrected. A corrected result makes that game's grades ineligible for aggregates, and a later grade correction does not restore them.
- **Not authorized:** implementation. The 0032 contract stays Draft.
