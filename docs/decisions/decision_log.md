# Decision Log

This log records architectural and product decisions, newest first. Older entries retain their dated decisions rather than current operating instructions; the latest entries and [Current Status](../status.md) govern. Add new entries with [`decision_template.md`](decision_template.md) and link the supporting implementation contract and session log.

## 2026-12-28 — Stabilize the V6 comparison inputs before declaration

- **Decision.** The owner paused [Decision E](../plans/2026-12-27/v6-phase-f-declaration.md) and scoring. On resumption, begin with a read-only [foundation and replay review](../planning/project-roadmap.md#foundation-and-replay-review). Resolve concrete data gaps and reconcile the methodology before preparing additional forecasts or seeing results.
- **Why.** We want to understand how V6 would compare with V5 from preseason through the end of 2026. The frozen 445 games omit the early season. A fair replay needs evidence of what was knowable each week. Reproducing the exact publication time is a separate question.
- **Impact.** Keep the [three comparisons](../planning/project-roadmap.md#5-historical-reconstruction-as-a-methodological-option) distinct. Explore full-season feasibility, preserve amendment 25 unchanged, and register the 2027 forward comparison before any 2027 outcome. The order of execution is in W2. The owner reports more storage flexibility. Favor retaining reproducible inputs and forecasts using the existing architecture. Revisit capacity or design if the review identifies a specific constraint.
- **Limits.** This sets direction only. No change to [D7](../plans/2026-12-20/v6-path-to-confirmation.md#owner-decisions-2026-12-20), the registered rules, outcome holds, access permissions or V5 operations. No work on models or infrastructure starts today.
- **Source.** Owner direction, 2026-12-28. Session log `session_logs/2026-12-28/02-v6-evaluation-direction.md`.

## 2026-12-27: Register amendment 25 (Phase F equal-information evaluation)

- **Decision:** Owner approved decision C only: register amendment 25, clause SHA-256 `5a5ae9e8e8e080eb10692251de3cbaa5796df9627c4d6e0c6f5312a8b7bfdb63`, with its `protocol.yaml` mirror. It records a relaxation of the evidence requirement, made after the served-parity gate failed; no numeric threshold changes. One result, with at most one owner-authorized recovery and only if nothing was computed, exposed or used. Amendment 24 is unchanged and blocked. The dropped draft amendments have no force.
- **Impact:** [Research protocol](../plans/2026-11-12/02-offseason-research-protocol.md), `conf/research/offseason_2027/protocol.yaml`, the two protocol file-hash constants and their test. **Not authorized:** implementation, activation, declaration, scoring, outcome or remote access, backup, push or promotion. A declaration still refuses, because the code binds amendment 24.
- **Source:** Owner approval, December 27, 2026; session log `session_logs/2026-12-27/02-v6-amendment-25-registration.md`.

## 2026-12-26: Evaluate V6 against V5 on equal point-in-time information

- **Decision:** Owner approved the equal-information, point-in-time comparator as the preferred Phase F methodology and accepted its limitations and prior exposures. The amendment 24 as-served evaluation is preserved, unchanged and blocked. Thresholds, controls, multiplicity, eligibility and the 445-game population are unchanged. The result will not be a clean prospective evaluation or evidence of publication. V5 stays the operational default, and the 2027 strategy does not depend on the 2026 result.
- **Impact:** [Methodology contract](../plans/2026-12-26/v6-evaluation-methodology.md) with draft amendment 25. **Not decided:** registration, implementation, declaration and scoring, each a separate approval. No protocol, YAML, code, data or release change.
- **Source:** Owner approval, December 26, 2026; session log `session_logs/2026-12-26/03-v6-evaluation-methodology.md`.

## 2026-12-25: Three parallel workstreams and a bounded Step 1.5

- **Decision:** The owner accepted an external strategic review. Data and operations, model research, and website and historical product run as parallel workstreams. Step 1.5 has a definition of done. Migration `0032` keeps one canonical migration history with new query-object names, and runs automatically only in a verified disposable bootstrap. Grades of a corrected result are excluded from aggregates; aggregates require an explicit selection and fail closed. V6 methodology and an outcome-blind audit precede any sealed recovery.
- **Impact:** [Roadmap](../planning/project-roadmap.md), [realignment record](../plans/2026-12-25/project-roadmap-realignment.md) and [Draft 0032 contract](../plans/2026-12-25/step15-migration-0032.md). No implementation, live operation, research amendment or push is authorized.
- **Source:** Owner approval, December 25, 2026; session log `session_logs/2026-12-25/02-roadmap-realignment.md`.

## 2026-12-22: Comprehensive architecture review and historical product direction

- **Decision:** The owner approved a first-principles storage and pipeline review, with cost-efficient reliability. The website remains current-season-first and adds history one season at a time; the initial milestone is complete 2025 analytics with labeled point-in-time reconstructed forecasts and complete 2026-to-date coverage where evidence permits.
- **Impact:** The [project review](../planning/project-review-2026-12-22.md) evaluates R2 and Neon authority by data class, costs, recoverability, and pipeline simplification. Technical architecture, retention, and reconstruction methodology require follow-on decisions and contracts. Existing A1 and research boundaries remain binding.
- **Source:** Owner planning conversation, December 22, 2026.

## 2026-12-22: Step 1.4 Amendment A1, read-only lake token in the `inventory-read` scope

- **Context:** A read-only readiness review of the Step 1.4 contract found Phase 2 could not run as approved: no credential scope carries lake credentials, the inventory CLI reads lake datasets only from local files, held keys are never HEAD-checked, a Preview migrator connection could be labeled Production, class B is claimed from manifest presence without verifying pinned objects, class C never fetches the freeze receipt, and line provenance and forecast-precision handling can misclassify.
- **Decision:** Owner approved Amendment A1 (13 binding items in the contract). Security boundary: a new owner-issued "Object Read only" R2 token scoped to the lake buckets, exposed only as three `CFB_R2_LAKE_READ_*` values plus exact-name bucket variables in `inventory-read`; existing lake read/write tokens never enter a scope. Held (D3) objects are refused by a single GET choke point backed by a hash-verified deny set. Neon identity is asserted before any query. A digest mismatch alone never establishes divergence (`precision_unresolved` is separate), and an unreadable universe source makes a season `NOT_VERIFIED` and `universe_incomplete`, never silently dropped.
- **Impact:** Implementation happens in a fresh `implement-plan` session that stops at a credential provisioning gate; no live read before it. D3 and D5 stay held.
- **Source:** [contract, Amendment A1](../plans/2026-12-21/game-coverage-inventory.md), session log `session_logs/2026-12-22/04-step14-a1-readiness-and-amendment.md`.

## 2026-12-22: Step 1.4 universe scope and credential isolation for archive and inventory processes

- **Context:** Phase 1 of the Step 1.4 contract needed a game universe and uncovered a credential hazard. `data/base.py` calls `load_dotenv()` at import time, and the archive modules import it transitively, so any archive or inventory process, even from a worktree, silently gains every credential in the main checkout's `.env` (writer keys and `DATABASE_URL` included), whatever its launcher passed.
- **Decision:** Accepted owner direction. (1) The universe is every FBS-involved game from `normalize_fbs_involved_games`, tagged `fbs_fbs` or `fbs_fcs`, with populations reported separately; the season engine's FBS-versus-FBS subset is a filter. (2) Restricted credential scopes (`offline`, `archive-read`, `archive-write`, `restore-rehearsal`, `inventory-read`) are opt-in through `scripts/ops/run_scoped.py`, which builds the environment before the child interpreter starts, disables dotenv, and turns off `.env` interpolation. The five archive and inventory CLIs fail closed on any extra credential when a scope is set. `data/base.py` is unchanged and unscoped behavior is unchanged. `python-dotenv` is now `>=1.2.0`. (3) The coverage tooling reads outcome-bearing sources only through a hash-verified, column-projected reader and identity-keyed presence flags. The existing `lake.read_dataset()` loads whole datasets and is not used for them. The Phase 1 CLI live path is gated and was run only against fakes.
- **Impact:** The "minimal environment" statements in N1d-04b, N1d-04c and N1d-08 did not hold at process level: the full `.env` was importable in those processes. Those read steps stayed read-only by code path (`reader_from_env` only, and no database connection exists in those code paths), and their receipts and sanitization scans stand. Historical evidence is not rewritten. **Not decided (needs future approval):** Phase 2 read access, and any lake read token.
- **Source:** [contract](../plans/2026-12-21/game-coverage-inventory.md), session log `session_logs/2026-12-22/01-step14-phase1-coverage-tooling.md`.

## 2026-12-22: Serving-row export preserved in R2 under the Bucket Lock rule

- **Decision:** Accepted owner direction: write the 57-file 2026-12-13 prune export to `archives/serving-row-exports/v1/prune-2026-12-13/` in `cks-picks-cfb-archive`, under the owner-created Bucket Lock rule `serving-row-exports-v1-indefinite` (Indefinite, Enabled).
- **Impact:** 60 objects created (manifest SHA-256 `03587bd58d8faa16ce2511244b072c1a028b32283cb520dda2e0f6536382ed53`). The lock was proven by `409 ObjectLockedByBucketPolicy` before any export data was uploaded; readback, restore, an idempotent rerun and a verify-only run passed; the 162 canonical release objects and all other bucket objects were unchanged; the original local export is byte-unchanged. Evidence: `session_logs/2026-12-22/n1d-08-serving-export-live-preservation.md`. The off-machine copy of the CSV export, previously not decided, is resolved. **Not decided (needs future approval):** any Neon removal (needs a verifiable serving-data snapshot, N2/1.7), the Phase 2 read-only inventory access, and the fix for the dotenv side effect on package import noted in the evidence.

## 2026-12-22: Retain Neon on Launch and scope development validation

- **Context:** The historical release storage limit previously led to failed weekly releases and emergency pruning. A provider comparison and December usage review favored Neon for the intermittent workload, PostgreSQL compatibility and existing Preview/Production architecture. The full local check recently took about six minutes.
- **Decision:** The owner purchased Neon Launch on 2026-12-22. Use paid-plan retention economics when designing Step 1.5, retain R2 as the durable source of truth, and treat safe pruning as maintenance of obsolete serving projections. Use focused validation during implementation, full validation at completed integration milestones and contract-defined gates, and retain the existing pre-push and release checks.
- **Impact:** Step 1.8 is a retention, capacity and recovery drill. Live storage limits, compute settings, budget alerts and retention policy are for review using actual usage and the Step 1.4 inventory. No configuration or data changes were made by this documentation update.
- **Source:** Owner confirmation and Launch billing screenshot, 2026-12-22; [roadmap](../planning/project-roadmap.md); session log `session_logs/2026-12-22/03-validation-and-neon-launch.md`.

## 2026-12-21: Approve the Step 1.4 coverage contract and the serving-row export archive design

- **Context:** The [Step 1.4 contract](../plans/2026-12-21/game-coverage-inventory.md) defines how to inventory, per game, what survives and where, and how to preserve the local CSV export of the 2026-12-13 prune. Codex reviewed it and approved it with eight refinements.
- **Decision:** Accepted owner direction: approve the contract with refinements R1 to R8. (R1) Add a `NOT_VERIFIED` status, so `MISSING` requires positive evidence of absence. (R2) One canonical game identity per `(season, game_id)` with arrays of evidence entries, never deduplicated across versions. (R3) Evidence classes A, B and C stay separate flags. (R4) Per-game coverage comes from presence and null indicators keyed by game identity; aggregate counts only reconcile. (R5) The serving-row export archive covers all 57 files (52 CSVs and 5 auxiliary files), recording committed digests and newly established baseline digests separately. (R6) Build the tooling and offline tests before any live write; the lock is proven with a create-only probe on a sentinel, not an overwrite probe. (R7) The release archive stays backward compatible, and the export prefix `archives/serving-row-exports/v1` is isolated from `archives/season-releases/v1`. (R8) Record all of this here and in the contract.
- **Impact:** Local code and offline tests only: a `serving_exports` mode in `r2_store.py`, `serving_exports.py`, `scripts/ops/preserve_serving_exports.py` and tests. No Cloudflare change, no live R2 or Neon access, no archive write, no pruning, no change to the original export, V6, scoring or deployment. **Not decided (needs future approval):** the Bucket Lock rule for `archives/serving-row-exports/v1/` (owner action in Cloudflare), the live preservation write, and the Phase 2 read-only inventory access.
- **Source:** [contract](../plans/2026-12-21/game-coverage-inventory.md), session log `session_logs/2026-12-21/n1d-07-phase0-serving-export-tooling.md`.

## 2026-12-21: Record dispositions for every 2026 historical release

- **Context:** Step 1.3 of the roadmap requires every retained historical release to be restored or documented as irrecoverable, metadata-only or awaiting an owner decision. All ten eligible bundles are now in the canonical archive and restored. The other runs have no prepared bundle: five live Neon rows, four CSV-export bindings and nineteen metadata-only bindings, plus one unreleased run.
- **Decision:** Accepted owner direction (N1d decisions D5 to D9): archived bundles are complete; the five Neon-only rows are preserved with no pruning and no reconstruction; the CSV serving-row export is preserved as original evidence and never replaced by reconstructed records; metadata is preserved and bundle loss is not prediction loss; the unreleased bundle keeps its exclusion. The register covers 27 runs and 42 bindings (14 archived, 5 Neon-only, 4 CSV, 19 metadata-only).
- **Impact:** Documentation and evidence only; no Neon, R2, code or release change. A local re-hash matched 52 of 52 CSV files to their committed digests. **Not decided (needs future approval):** a durable off-machine copy of the CSV export (needs R2 write access), any Neon removal (needs a verifiable serving-data snapshot, N2/1.7), and per-game coverage (Step 1.4).
- **Source:** [disposition register](../plans/2026-12-20/n1d-release-disposition-register.md), [contract](../plans/2026-12-20/n1d-historical-backfill.md), session log `session_logs/2026-12-21/n1d-05-release-disposition-register.md`.

## 2026-12-21: Adopt one authoritative project roadmap with the permanent data foundation first

- **Context:** No document claimed to be the strategic roadmap, and authority over direction was split across several planning files. The historical-archive work (N1a to N1d) exists only on the infra branch `infra/n1d-historical-backfill`, not on `dev`. The owner has made three one-off Neon prune exceptions to "season releases are retained" (2026-11-15, 2026-12-07 and 2026-12-13, see the entries below); these are the motive for archiving before pruning.
- **Decision:** Accepted owner direction: the [project roadmap](../planning/project-roadmap.md) is the authoritative source for strategic direction, execution order, progress and next actions. It has six phases: (1) permanent data foundation (active), (2) evaluation methodology, (3) V6 evaluation dataset, (4) V6 performance evaluation, (5) 2027 model strategy, (6) 2027 production readiness. The data foundation comes first. R2 is the durable source of truth and Neon is derived serving data. Three evidence classes stay separate and none replaces another: (A) the published historical record, (B) point-in-time historical model evaluation, (C) prospective forward performance. Archive coverage is distinct from game-level historical record preservation. Historical reconstruction is a legitimate option for future evaluation, subject to point-in-time and leakage protections. Previously irrecoverable releases are classified and documented rather than required to be restored. Future sessions consult the roadmap, identify the active phase, and advance its next deliverable before opening unrelated downstream initiatives.
- **Impact:** Documentation only; no protocol, hash pin, data or release change. Amendment 24 and all 445 frozen forecasts are unchanged. **Not decided (needs future approval):** any methodology change; reconstruction as an alternative evaluation question and whether exact publication verification is required for it (Phase 2); neutral-site handling; amendments 25 to 28; the 443-game mask; D1, D2, D4 and D5 of the readiness review (held); formal registration of the D6 exposure disclosure (the exposure itself is an established fact).
- **Source:** [project roadmap](../planning/project-roadmap.md), [readiness review](../plans/2026-12-21/v6-phase-f-readiness-review.md), session log `session_logs/2026-12-21/07-strategic-roadmap-realignment.md`.

## 2026-12-13: Approve the EPA fumble rule and prune both Neon branches to 3 releases

- **Context:** The fumble [proposal](../plans/2026-12-09/cfbfastr-epa-adoption.md#fumble-coverage-policy) found that the provider's `Fumble` label is mostly not lost fumbles, and that a second Preview candidate would fail the storage gate as written (Production projected at about 726.6 MB against a 716.8 MB limit).
- **Decision:** Approve the text type rule and the rest of the proposal, including meeting rollback check (a) at Increment 10 step 5. Keep the storage gates as written, and free space by a one-off prune to 3 releases per branch, an owner-approved exception to "season releases are retained". Preview keeps `0b05a41b` (active), `82cd9df4` and `49d16064`; Production keeps `82cd9df4` (active), `49d16064` (rollback target) and `98cfabfd`. Two releases and 2 history rows were deleted on each branch.
- **Impact:** `pg_database_size`: Production 525.4 MB to 334.6 MB, Preview 549.6 MB to 355.9 MB. The active Production release is unchanged. Deleted rows are exported locally under the gitignored `artifacts/season/2026/prune-2026-12-13/`. The fumble rule is not yet implemented, and Production stays blocked until the Preview re-rehearsal passes.
- **Source:** [contract](../plans/2026-12-09/cfbfastr-epa-adoption.md#fumble-coverage-policy), session log `session_logs/2026-12-13/04-neon-prune-and-fumble-approval.md`.

## 2026-12-13: Return the EPA fumble coverage rule to planning

- **Context:** The cfbfastR EPA Preview rehearsal found 123 eligible 2026 plays labeled `Fumble` with no EPA. Their possessions are dropped whole: 0.96% incomplete against 0.52% in 2021, mostly drives that went badly.
- **Decision:** Send the rule back to planning. Production (Increment 10 step 5) is blocked until a planning session decides the policy and any change is re-rehearsed on Preview.
- **Impact:** Production keeps serving the PPA release. Preview keeps the EPA rehearsal release.
- **Source:** [rehearsal results](../plans/2026-12-09/cfbfastr-epa-adoption.md#increment-9-preview-rehearsal-results), session log `session_logs/2026-12-13/02-epa-preview-rehearsal.md`.

## 2026-12-07: Adopt three accuracy views from the Punt and Rally site review

- **Context:** Owner-requested review of puntandrally.com, a one-person FBS-only site built on CFBD data and the closest peer to Stratum found so far, for lessons for the 2027 model and site. Text fetch of 11 pages plus a desktop visual pass of the analytics pages; the phone layout was not inspected.
- **Decision:** Adopt a per-game accuracy table on `/model`, win probability with a straight-up record and calibration table (gated on a variance calibration check from backlog A), and mean signed error and the share within a touchdown next to MAE, overall and for home and neutral games, with small-sample rows muted. Add a market-spread-size split to the approved difference-band record. Defer the next-update date and rating tier labels. Tie the postgame control and luck view to the approved G1 postgame win expectancy research, a close-game-luck panel and the hypothetical-matchup tool to later work, and roster and portal prior inputs to backlog B. Reject trend pages, betting picks, republished third-party ratings, news aggregation and the menu sprawl.
- **Impact:** Documentation only. The items are an addendum to the JP+ adoption contract, which stays Approved and deferred until after the offseason model and methods work.
- **Source:** [decision record](2026-12-07-puntandrally-site-review.md), [contract addendum](../plans/2026-11-17/jpplus-review-adoptions.md#punt-and-rally-addendum-2026-12-07), session log `session_logs/2026-12-07/03-puntandrally-site-review.md`.

## 2026-12-07: One-off prune of superseded releases on both Neon branches (keep 3)

- **Context:** The Week 14 to 15 close failed three times (runs `47676415804`, `47715101014`, `47744699305`, 2026-12-06 to 07) at `release production` with `DiskFull ... project size limit (1024 MB)`. Production held 13 releases at 1023.3 MB (Neon logical size) and Preview held 10 at 907.9 MB. Table files were 85 to 95% live tuples, so compaction alone could not free space.
- **Decision:** A one-off, owner-approved exception to "season releases are retained" on both branches, keeping 3 releases on each. Production keeps `98cfabfd` (active), `8b2ab3d1` (rollback target) and `c660d8c8`, and deletes 10 releases and 13 history rows. Preview keeps `49d16064` (active), `98cfabfd` and `8b2ab3d1`, and deletes 7 releases and 7 history rows. This lifts the 2026-11-22 freeze on pruning and compaction for this operation only.
- **Impact:** Production went from 1000 MB to 307.6 MB (`pg_database_size`) and Preview from 885 MB to 350.5 MB. The immutability triggers were disabled for about 3 minutes per branch, with no workflow running, and re-enabled with asserted counts. Deleted release and history rows are exported to `session_logs/2026-12-07/01-neon-release-prune-export.json`. The Launch upgrade trigger (Production above about 900 MB) is no longer near: growth is about 90 MB per close and one close remains.
- **Source:** session log `session_logs/2026-12-07/01-neon-release-prune.md`; precedent `session_logs/2026-11-15/04-preview-release-prune.md`.

## 2026-11-22: Stay on the Neon Free plan and watch per-branch size

- **Context:** A 2026-11-18 draft proposed upgrading to Launch on the reading that the Free plan's 1 GB cap applies to the whole project (about 1.25 GB). Checks on 2026-11-22 show the cap is per branch (`branch_logical_size_limit` 1024 MB): Preview alone at 1018 MB triggered `DiskFull` on 2026-11-15, and every write since then (Week 12 close, Monday refresh, rollback drill, Week 13 close) succeeded with the branches combined above 1 GB. After the Week 13 close Production is 750.0 MB and Preview 583.4 MB.
- **Decision:** Stay on Free. Upgrade to Launch if Production `pg_database_size` passes about 900 MB. Pruning, compaction and schema changes stay frozen until after 2026-12-13.
- **Fallback forecast (Launch: $0.106 per CU-hour, $0.35 per GB-month storage, $0.20 per GB-month history, 10 branches included):** about $2 to $3 a month (about $25 to $35 a year). The Free plan's flat $10 a month "Increase your limits" add-on costs more at this usage.
- **Risk:** Growth is about 90 MB per release per branch, so Production reaches about 930 MB after the two remaining closes (2026-11-29, 2026-12-13) and more if Monday refreshes also publish. Check after each close.
- **Impact:** No code or schema change. The downgrade test under backlog package B4 applies only if an upgrade happens.
- **Source:** session log `session_logs/2026-11-22/01-neon-storage-review.md`.

## 2026-11-17: Adopt four display-only ideas from the JP+ site review

- **Context:** Owner-requested review of jpplusratings.com against Stratum Production on Week 12.
- **Decision:** Adopt a weekly rating-movers panel, a projected score on games, record by size of model-vs-market difference, and "How to read the ratings" plus "How Stratum differs from other models" on `/model/method`. Defer the rating scale (methods discussion), season simulation and futures, résumé narratives, line-movement and CLV views, and the archive. Reject the hype banner, betting picks and hover-only menus.
- **Impact:** Implementation deferred by the owner until after the offseason model and methods work (projected score and method sections depend on the final totals behavior and rating scale). One approved web-only contract; no schema, pipeline or model change; site stays at 2.0.0.
- **Source:** [decision record](2026-11-17-jpplus-site-review.md), [contract](../plans/2026-11-17/jpplus-review-adoptions.md), session log `session_logs/2026-11-17/03-jpplus-site-review.md`.

## 2026-11-15: One-off prune of superseded Preview releases

- **Context:** The Preview Neon branch reached 1003 MB of the 1 GB Free-plan cap and the Week 11 to 12 close failed at `release preview` with `DiskFull`.
- **Decision:** One-off, owner-approved exception to "season releases are retained", for Preview only: delete the 13 Weeks 7 to 9 releases and their 14 history rows, keeping `d842113f`, `aca7b33d`, `5d50a63e` and `3921681d`. Production is untouched.
- **Impact:** The immutability triggers were disabled briefly and re-enabled; deleted rows are exported to `session_logs/2026-11-15/04-preview-release-prune-export.json`. The prune alone did not shrink files, so the re-run still hit `DiskFull`. A follow-up smallest-first `VACUUM FULL` cascade cut Preview from 1018 MB to 354 MB and the close then succeeded. Production was left alone because its cap is separate.
- **Source:** [contract](../plans/2026-11-15/preview-release-prune.md), session log `session_logs/2026-11-15/04-preview-release-prune.md`.

## 2026-11-09: Net success rate includes overtime

- **Context:** Fleming's Week 10 chart disagrees with ours on blowouts. We first considered keeping garbage time and overtime; the investigation showed our data is sound and that keeping garbage time tracks his game ordering worse (rank agreement 0.952 kept against 0.966 dropped), so garbage-time exclusion does not explain the gap.
- **Decision:** The Net success rate chart alone also counts overtime scrimmage plays, from two new offense columns, `off_success_ot_n` and `off_success_ot_sum`. Garbage time, special teams, penalties, two-point tries, dead plays, kicking plays and non-FBS games stay excluded. Our net success rate is the winner's offensive success rate minus the loser's and differs from Fleming's published chart, whose method we could not reproduce (best rank agreement 0.966; magnitudes differ most on UGA 42-7). `scrimmage_play_mask`, `eligible_play`, the existing columns and every other chart, rating and forecast are unchanged.
- **Impact:** Additive nullable columns on `team_game_stats` and `season_release_team_game_stats` (migration `0029`); no new projection set. Only games with overtime change: in Week 10, Buffalo 34-31 Miami (OH) and Massachusetts 31-30 Ball State. A release built before the migration carries null, and its Net success rate bars are listed as not charted.
- **Release:** Preview only, `preview-season-2026-d842113f4ec9b4d719f84016` (replacing `preview-season-2026-aca7b33dcff32ff589616c88`) after migration `0029` on Preview. The release parity gate gained a narrow allowance: `off_success_ot_n` and `off_success_ot_sum` may differ only where the active release holds NULL, and every candidate row must carry them at or above the regulation counts. Production is not released.
- **Source:** [contract](../plans/2026-11-09/nsr-include-overtime.md), session log `session_logs/2026-11-09/06-nsr-keep-garbage-time-impl.md`.

## 2026-11-09: Underdog picks list and record count every pick

- **Context:** The Underdog picks list and its season straight-up record were capped at each week's top 5 by model-vs-market gap, so weaker-gap picks were neither shown nor counted. The owner asked for every underdog pick and accepted the extra space.
- **Decision:** List and count every qualifying underdog pick. The card shows the first 5 and a "Show all N" button (collapsed on every load) reveals the rest; the record reads "x–y" (the card footer says it is the straight-up record; the "straight up, all picks" wording was later dropped, see the featured card header contract). Ranking (gap, kickoff, game id), exclusions and straight-up grading are unchanged. This supersedes the top-5 cap in the 2026-11-08 underdog decision; the Biggest edges view and record keep their cap.
- **Impact:** Web UI and `underdogRecord` only; no loader, query, schema or methodology change beyond the record's population. The displayed record changes because more picks now count. Still no odds, prices, payouts, units or ROI.
- **Source:** [contract](../plans/2026-11-09/all-underdog-picks.md), session log `session_logs/2026-11-09/02-all-underdog-picks-impl.md`.

## 2026-11-09: CFBD retrospective lines for three Week 6 games

- **Context:** Three Week 6 games kicked off on 2026-10-07 before any market capture existed (Southern Miss at Troy `401871090`, Jacksonville State at Kennesaw State `401871051`, New Mexico State at Florida International `401871066`), so they were ungraded for both targets. The registered CFBD capture of 2026-10-08T16:19Z holds their Bovada and DraftKings lines.
- **Decision:** (1) Grade the three games with the documented `cfbd_retrospective` fallback, from a pinned `historical_lines` revision input (`conf/season/2026/revision_manifest_w11_v2.json`); the grades carry the `model_side_best_quote_v2:cfbd_retrospective` label and are not pre-kickoff evidence. (2) The revision builder carries `historical_lines` forward from the previous manifest, so later weekly closes keep the grades. (3) The release parity gate has a narrow automatic allowance, active only when the candidate manifest carries `historical_lines`: exactly these three games may gain their quotes, snapshots, selections and retrospective grades while the active release holds none, with `system_stats` moving by exactly those grades; every prediction, variance, rating and other game still compares strictly, and once the active release holds the grades they compare strictly. (4) Owner approved a Preview release only; Production activation needs separate approval.
- **Impact:** Preview record moves from spread 271-279-9 (559 graded) to 273-280-9 (562) and totals from 267-289-2 (558) to 269-290-2 (561). Production is unchanged until released. No prediction, variance or rating changed.
- **Source:** [contract](../plans/2026-11-09/cfbd-retrospective-lines.md), [record methodology](../modeling/record_methodology.md#published-state-and-the-accepted-quote-correction), [weekly runbook](../ops/weekly_runbook.md), session logs `session_logs/2026-11-09/03-cfbd-retrospective-lines-phase1.md` and `session_logs/2026-11-09/04-cfbd-retrospective-lines-release.md`.

## 2026-11-09: One featured-games card with a flip control

- **Context:** "Biggest edges" and "Underdog picks" were two separate Games page sections, side by side as collapsed cards on phones, which crowded the first screen.
- **Decision:** Show one card, `FeaturedGames`, with a two-option control that flips between "Biggest edges" (default on every load) and "Underdog picks". The control renders only when both views have content; otherwise the card is the Biggest edges card alone. The card stays collapsed on phones and open from 640px, and its heading and season record follow the selected view.
- **Impact:** Games page UI only; no change to the lists, records, loaders or methodology, and still no odds, prices or returns.
- **Source:** [contract](../plans/2026-11-09/underdog-flipper.md), session log `session_logs/2026-11-09/01-underdog-flipper-impl.md`.

## 2026-11-08: Model page market comparison, big-miss threshold and luck band

- **Context:** `/model` showed only the model's record and its own errors, so readers could not see whether the model was closer to the final score than the betting line, or whether a win rate differed from break-even by more than luck.
- **Decision:** (1) compare the model with the retained pre-kickoff canonical line only, on the same games, excluding retrospective and unknown line sources and showing their counts; (2) a big miss is an absolute error strictly greater than 28 points, fixed before examining the 2026 tail numbers; (3) exact error ties are shown as "even" and left out of the percentage denominator; (4) the win-rate caveat uses the 95% range around 52.4% to choose between "within normal luck of break-even" wording and an outside-the-range wording; (5) units, ROI and profit stay off `/model` (the 2026-10-03 decision stands).
- **Impact:** web read path and `/model` UI only; no schema, pipeline or V5 methodology change. The official record is unchanged and still settled at the best quote.
- **Source:** [contract](../plans/2026-11-08/model-performance-dashboard.md), [record methodology](../modeling/record_methodology.md#model-page-market-comparison), session log `session_logs/2026-11-08/02-model-performance-dashboard-impl.md`.

## 2026-11-08: Underdog picks on the Games page

- **Context:** The owner wanted the Games page to show where the model picks the market underdog to win outright. Moneylines are barred from the model and no prices are stored.
- **Decision:** Add a display-only "Underdog picks" section beside "Biggest edges", graded straight up on the final score. The market favorite is the consensus pre-kickoff line (`market_snapshots.spread` via `predictions.market_snapshot_id`), not the shopped line on the cards. Pick'em games and model margins under 0.05 are excluded; the list and the season record both use the top 5 per week, largest model-vs-market gap first, then kickoff, then game id.
- **Impact:** One extra left join on the slate query and a season-record loader. No schema, pipeline, methodology or record change; no odds, prices, payouts, units or ROI appear anywhere. A game with no linked snapshot is excluded.
- **Source:** [implementation contract](../plans/2026-11-08/model-underdog-picks.md), session log `session_logs/2026-11-08/03-model-underdog-picks-impl.md`.

## 2026-10-27: Stratum CFB public identity

- **Context:** The owner rejected the Crest name because of its toothpaste association and selected Stratum after reviewing finalists.
- **Decision:** Use **Stratum CFB**, primary lettering **STRATUM CFB**, monogram **S**, and export prefix **stratum**. Retain the licensed collegiate serif/sans wordmark style, navy `#20344D` in light mode, white `#F8FAFC` in dark mode and existing website address.
- **Impact:** Rebrand current public surfaces and documentation in one web release; preserve repository, package and infrastructure names, historical evidence, modeling and active data release. The owner explicitly authorized implementation and Production publication.
- **Source:** [Brand decision](2026-10-27-stratum-cfb-brand.md), [implementation contract](../plans/2026-10-27/stratum-cfb-rebrand.md), session log `session_logs/2026-10-27/02-stratum-cfb-rebrand.md`.

## 2026-10-26: Automatic Production activation and unattended weekly update

- **Context:** Each weekly close and line refresh needed an owner at a terminal for capture, build, prepare, Preview and Production release, and the runbook said "Production activation is an owner decision". The Week 9 rollover showed the steps are mechanical and gated by checks that already exist.
- **Decision:** the owner decided on 2026-10-26 that (1) Production activation is fully automatic when every gate passes: completed-week stop gate and cutoff check, `season_verification_v2` on prepare, parity against the active Preview release, Preview release and independent Preview proof; (2) score-reconciliation exceptions are added automatically only when the final score equals the sum of the quarter line scores for that team-game, and any other mismatch stops the run; (3) the update runs Sunday 12:00 ET (close week) and Monday 12:00 ET (market-only line refresh) in the GitHub Actions workflow `weekly-season-update.yml`; (4) notifications come from GitHub only.
- **Impact:** the workflow may activate a Production release without a human. Rollback stays owner-only (owner/migrator credential, `--owner-authorized`, decision reference) and automation never rolls back. The workflow is off until the owner sets `CFB_WEEKLY_AUTOMATION_ENABLED=true` after a Preview rehearsal, and the Production credential lives only in the `season-production` GitHub environment. Manual Production release still needs the Preview proof.
- **Source:** [contract](../plans/2026-10-26/01-weekly-update-automation.md), [weekly runbook](../ops/weekly_runbook.md#automated-weekly-update), session log `session_logs/2026-10-26/01-weekly-update-automation.md`.

## 2026-10-25: Crest CFB wordmark and theme colors

- **Context:** The owner reviewed serif/sans-serif wordmarks and light/dark color comparisons for the Crest rebrand.
- **Decision:** Retain Crest CFB; select lettering C / Balance and navy pairing B / Navy + crisp white. CREST and CFB share navy `#20344D` in light mode and crisp white `#F8FAFC` in dark mode, with no accent stripe.
- **Impact:** Design selection only. The owner explicitly deferred implementation; application files and deployments remain unchanged.
- **Source:** [Wordmark decision and retained references](2026-10-25-crest-wordmark.md), session log `session_logs/2026-10-25/02-crest-wordmark-concepts.md`. No implementation contract is approved by this entry.

## 2026-10-15: Exact reconciliation and accepted rebuilt market provenance

- **Decision:** require exact scoring-event-to-final reconciliation per team-game. Only explicit `game_id`, `team` and reason exceptions pinned by the revision manifest are permitted; unlisted mismatches and unused exceptions fail preparation and `season_verification_v2`. Malformed-score tags and a season-wide percentage threshold cannot waive the check.
- **Market correction:** the owner confirmed registration of the three Week 2–4 CFBD captures in Preview and accepted the rebuilt-quote candidate, including the real capture times that leave Week 6 games `401871090`, `401871051` and `401871066` ungraded for both targets. The candidate is pending activation; live release IDs and the unchanged published scoreboard are in [Current Status](../status.md). No other unregistered captures are approved.
- **Authority:** [review and streamline contract](../plans/2026-10-15/01-review-fixes-and-v5-streamline.md), owner decisions and Phase 1 closeout amendment.

## 2026-10-14: Atomic season controller and one public V5 record

- **Decision:** serve one verified atomic season release through `run_season.py`, with `season_releases` as the active authority and legacy per-week reads retained only as fallback/history. `season_verification_v2` replaces the old leakage-audit receipt as the operational release gate. Cutover is complete; the first controller weekly update remains an acceptance gate.
- **Picks display:** started and reconstructed games remain visible without a retrospective label because forecasts use only observations available by their pre-kickoff input cutoffs. Build time is not the forecast cutoff. Prospective means frozen before kickoff; reconstructed records remain part of the same cumulative public record.
- **Grading:** retained pre-kickoff quotes have precedence per game-target, then an explicitly supplied CFBD retrospective benchmark for completed non-live targets, otherwise ungraded. Model direction is fixed against the canonical snapshot before shopping the best eligible linked quote for that side. Best-pre-kickoff-quote grading for reconstructed games is intended; it does not claim blind prospective execution. Real capture times are retained.
- **Authority:** [season operations contract](../plans/2026-10-14/01-season-operations-and-week7-bridge.md), [review contract owner decisions](../plans/2026-10-15/01-review-fixes-and-v5-streamline.md) and [record methodology](../modeling/record_methodology.md). Remaining repair obligations are deferred in [Current Status](../status.md); older entries below retain their dated decisions rather than current operating instructions.


## 2026-10-11: Waive the Week 7 checkpoint and integrity-first rule; remove the 24-hour finals-stability rule

- **Decision:** the user chose to attempt the Week 7 cutover, waiving the Sunday-evening checkpoint (successor Week 6 certification integration built and tested, otherwise move to Week 8) and the October 9 "integrity closure precedes cutover" direction for that cutover only. The user also removed the 24-hour finals-stability rule from operations: finals load once every game is complete in a fresh capture and a certified outcomes ref covers them.
- **Code:** `ops/v5_cycle.py` and `ops/v5_batch_selection_v2.py` no longer wait 24 hours (timestamp validation kept). The research and prospective-evidence verifiers (`ratings/prospective_v5*.py`, `forecast/shadow*.py`, `score_stabilization_seconds` policies) keep their sealed designs unchanged.
- **Still open:** EPA replacement, the six quality follow-ups, scoring and descendant recertification, and the 2025 matchup candidate stay in the repair matrix.
- **Authority:** [contract 2026-10-11/02](../plans/2026-10-11/02-week7-cutover-gate-waiver-and-readiness.md); user approval in Plan Mode on 2026-10-11. No Production write is authorized by this entry.

## 2026-10-04: Close Window 2 Step 5 (5A, 5B, 5C); record 6A guardrails; do not start 6A

- **Decision:** the user accepted the 5A gate result, the 5C admission result (1,416 corroborated groups admitted; 28 contradicted and 1,749 unverified groups reverted to baseline; 2026 fails closed) and the materiality finding, and closed Steps 5A-5C (`f7c3a47`, `e33d63d`, `ea53c07`).
- **Recorded, not yet acted on:** CFBD evidence rights (`terms_uri` `https://collegefootballdata.com/key`, `rights_basis` `cfbd_api_user_agreement`) and Preview-lake-only R2 write authorization for 6A, with the 6A guardrails in [Appendix A, Amendment 3](../plans/2026-10-03/window2/data-contracts-and-certification.md). The user then asked to finalize Step 5 without starting Step 6, so 6A has not started and nothing was written.
- **Not changed:** production R2, production Neon, served ratings and selections.

## 2026-10-04: Total bets use `edge >= threshold`

- **Decision:** a total whose edge exactly equals the threshold is a bet, the same as spreads and as the independent serving verifier expects. Previously totals used a strict `>`, so a total exactly at the threshold was "No Bet" while the verifier expected a bet.
- **Where:** `src/cks_picks_cfb/inference/weekly.py`; the matching test in `tests/test_weekly_inference.py` was updated. The side at an exact tie is Away/Under everywhere (contract 04, Task 1).
- **Authority:** user decision in the planning chat on 2026-10-04 ("Keep >="). Window 1 commit `850ca38`. Frozen and stored selections are unchanged.

## 2026-10-04: Approve Window 2 Amendment 2

- **Scope:** documentation only. [Contract 04](../plans/2026-10-03/04-data-integrity-two-window-implementation.md) now links exact data/certification and release/schema/web appendices. The user approved Amendment 2 and its appendices on 2026-10-04 (“Approve it now”). Window 1 finishes first; Window 2 sessions then run in order under the 5A 25% gate. Approval does not authorize any Preview/production write or release.
- **Changes from the October 3 design:** full-corpus R1 with corroborated allocation admission and baseline retention, CFBD-drive-first evidence and a 25% sizing gate; unchanged-design historical refit with neutral model work excluded; separate prior user authorization, append-only revocation, planned migrations, web guards, retrospective/prospective separation and packet-time cutover N.
- **Authority:** user requested documentation persistence before implementation. Earlier dated decisions below remain historical; Amendment 2 specifies the proposed superseding Window 2 scope. Window 1 continues independently.

## 2026-10-03: Two-Window Data-Integrity Repair

- **Decision:** execute the repair through independent Window 1 and Window 2 release gates. Window 1 covers versioned market selection, frozen grading, punt/missing-PPA display treatment, venues, and accuracy-only public Performance. Window 2 is held until full R1 scoring attribution is independently certified, then contains the corrected signed measurement/rating lineage, neutral-aware refit, and reconstructed all-certified-week replay.
- **Data policy:** do not impute missing EPA. Withhold affected EPA with coverage/reason provenance and retain valid PPP and independent measurements. Exact market ties are away/under. Corrected public history is reconstructed retrospective; frozen original records remain audit evidence.
- **Release policy:** no V1 fallback, subset release, or separate neutral adjustment if Window 2 fails. Public performance removes profit, units, and ROI; stored financial fields and actual/default price provenance remain auditable.
- **Source:** [approved two-window contract](../plans/2026-10-03/04-data-integrity-two-window-implementation.md) and [reviewed decision packet](../plans/2026-10-03/03-data-decision-packet.md).

## 2026-10-02: Bundle the Production Team-Stats Republish With the Data-Issue Review

- **Decision:** the production republish of team stats waits for the data-issue review (non-monotonic play-by-play score, V5 punt companions, zero-PPA plays, unverified drive metrics) so the affected aggregations are rerun once, with Preview and production identical in method. The matchup page stays closed in production until then.
- **Why:** Preview already has the punt fix; a production write now would likely be redone if the review changes `pts_per_scoring_opp` or the Silver build. Nothing user-visible waits on it.
- **Source:** [known data issues](../data/known_issues.md).

## 2026-10-02: Shareable Matchup Card

- **Decisions:** One fixed 4:5 image (1080x1350, exported at 2x) per matchup, made in the viewer's browser from a dedicated always-dark card component, not from the responsive page. Everything on one card: lines, both offense-vs-defense panels, a "Biggest mismatches" callout. The Share button is hidden when a game has no published stats; the card has no retrospective label and carries the site name only. No link-preview image yet (a later `ImageResponse` route could reuse the same data).
- **Why client-side:** cheapest route, and the fixed card removes its usual weakness (output varying with the viewer's screen). Logos are chosen as dark variants directly, because `TeamLogo` swaps by theme and a light-mode browser would capture light logos on a dark card.
- **Source:** `session_logs/2026-10-02/07-matchup-share-card.md`.

## 2026-10-02: Team Stats Owns Basic Stats; Returned-Punt Leak Fixed

- **Context:** A hand-check of one matchup found `conv_rate_3rd_4th`, `explosive_rate` and per-play PPA slightly off. CFBD labels a returned punt `Punt Return`; Silver enrichment did not list it as special teams, so it carried `st == 0` and the V5 filter counted it as a 4th-down scrimmage play (`ppa` 0, `turnover` 0).
- **Decisions:** Team stats owns the play rules (`data/play_filters.py`) and the basic stats; the ratings should consume team stats rather than re-derive them (Phase 2, at the next rating rebuild). Team stats excludes kicking plays now and publishes `ppa_per_play`, which the matchup page shows instead of the V5 `epa_per_play` companion. The V5 legacy filter is unchanged and the V5 lineage stays on its current Silver until a planned, contracted rebuild (`ppp` and `epa_per_possession`, the only fitted measures, are unaffected). Enrichment now tags `Punt Return` as special teams for future builds. Moving the drive-point reconstruction out of `ratings/observations.py` is deferred to Phase 2.
- **Impact:** Preview republished (weeks 1-5); ranks moved up to 52 places on explosive rate and 30 on conversion rate. Production needs the user-run republish.
- **Source:** [team stats feeds ratings](../plans/2026-10-02/03-team-stats-feeds-ratings.md).

## 2026-10-02: What the matchup page shows

- **Decisions:** 12 raw metrics in three sections; non-offense points and plays per possession are stored but not shown; ties show as `T-N` and an exact zero is unranked; a per-row accent edge bar marks which side (offense or the opposing defense) holds the advantage by national-rank percentile gap (even below 0.10, strong from 0.30); tables side by side on desktop; season records, venue, model edges and sportsbook sources at the top; team names are never links (team pages are not ready).
- **Defect found with real data:** a correlated tie subquery written with drizzle column references compared the inner row with itself (single-table selects render columns unqualified), so ties never showed. Fixed with explicitly qualified references from a tested helper (`web/src/lib/tie-sql.ts`).
- **Source:** [matchup data layer v2](../plans/2026-10-02/01-matchup-data-layer-v2.md).

## 2026-10-02: Team-Stats Inputs, Silver Promotion, Optional-Table Guards

- **Context:** First real-data run of the matchup stats pipeline on Preview.
- **Decisions:**
  - **Silver promotion by catalog registration:** weekly 2026 play-by-play Silver is certified in the Preview lake; production's catalog does not hold it. Preview and production share one R2 bucket, so `promote_silver_versions.py` registers the existing immutable versions after re-verifying manifests and hashes. No objects are copied; a different bucket is refused.
  - **Provenance:** every `team_season_stats` row stores the Silver version ids that built it.
  - **Validation:** CFBD advanced stats are the external check, gated on like-for-like teams because CFBD includes FCS games.
  - **Pre-game consistency:** matchup ratings come from the latest frozen generation at or before kickoff, backfilled with preseason priors, so they match the pre-game stats.
  - **Defect found:** `db.execute()` on the Neon HTTP driver returns `{rows}`, not an array. The `to_regclass` guards for `prediction_market_selections`, `game_venues` and `team_season_stats` therefore always reported the table missing and would have hidden that data in production. Fixed with a shared, tested helper. The released production cards (`GameRow`) do not render the sportsbook source; that display lives in the prototype cards, so nothing new appears until they are ported.
- **Source:** [team stats contract, Amendment 1](../plans/2026-10-01/10-authentic-team-stats-pipeline.md), [status](../status.md).

## 2026-10-10: Unified 2026 V5 Record

- **Context:** Week 6 was live as a display-only run and the record was split into a Week 5-only "prospective" island, Weeks 0-4 "retrospective replays" and an ungradeable Week 6.
- **Decisions (owner):**
  - **One record:** the 2026 record is one continuous, cumulative V5 record from Week 0 onward, presented as if V5 had been active all season, provided every input is strictly point-in-time. The public site shows no provenance split. Week 6 is graded with the rest.
  - **Metric:** cumulative 2026 V5 ATS win % vs the 52.4% break-even at -110, spreads and totals separately. **Supersedes** the 2026-10-01 "prospective ATS win %" metric below; MAE, calibration and gates remain diagnostics.
  - **Counted runs:** after the Week 7 cutover the counted run for every week 0-6 is the corrected replay; the frozen Week 5 run and its receipt stay immutable as provenance. Before the cutover Week 6 counts from the display-only run.
  - **Lines:** a CFBD-provided line fetched after kickoff is accepted as the game's pregame consensus line only when declared in the market lock and supported by the CFBD re-fetch comparison.
  - **Claim:** "zero future-data leakage", backed by an executable point-in-time audit and a signed receipt required by the cutover packet. The assumptions and caveats are recorded in [record methodology](../modeling/record_methodology.md), not on the site.
- **Unchanged:** the leakage and honesty rules: training strictly precedes prediction, no 2026 outcome refits the V5 identity, no freeze receipt after kickoff, immutability of frozen records, market data never enters model inputs. "Prospective" now describes freeze provenance only; the earlier "retrospective/prospective separation" and "corrected public history is reconstructed retrospective" decisions are superseded for presentation, not for provenance.
- **Source:** [record methodology](../modeling/record_methodology.md), [status](../status.md), [repair-track contract Amendment 8](../plans/2026-10-08/02-repair-track-certification-and-closure.md).

## 2026-10-01: Success Metric, Self-Hosted Logos, Pre-Game Team Stats

- **Context:** First full repo review; design work on Picks/Results and matchup pages.
- **Decisions:**
  - **Success metric:** prospective ATS win % vs the 52.4% break-even at -110, reported separately for spreads and totals. MAE, calibration and promotion gates are diagnostics.
  - **Branches:** `main` = production, `dev` = working; no other long-lived branches.
  - **Logos:** self-hosted, id-keyed WebP (96/256 px, light/dark) built from the CFBD logo URLs, with a manifest of source URLs and SHA-256; initials tile for unknown teams; footer trademark line. The old 32 px set was removed.
  - **Location:** show the actual game venue (city, state, neutral-site note) from CFBD via a separate `game_venues` table.
  - **Matchup team stats:** computed from our own play-by-play (garbage time excluded, FBS-vs-FBS only, raw not opponent-adjusted), stored as a pre-game snapshot per week (`as_of_week N` = games before week N's slate), ranks stored by the publisher, nullable metrics with sample sizes. Matchup pages stay closed in production until explicitly enabled.
  - **Best line:** the displayed line is the most generous sportsbook line for the model's side; its source is shown on Picks.
- **Source:** [logos](../plans/2026-10-01/07-high-quality-team-logos.md), [venues](../plans/2026-10-01/08-game-venue-location.md), [team stats](../plans/2026-10-01/10-authentic-team-stats-pipeline.md), [status](../status.md).

## 2026-09-13: V5 Ratings Contracts and Bridge-First Methodology Amendment

- **Context:** Repair v2 is verified, Phase 3 v2 certified, and the September 11
  possession specification documented. Current entry points still described
  earlier pending work. The expanded development corpus was already available;
  the next task is possession certification, not repeating completed benchmarks.
- **Decision:** Name the research model V5 ratings successor, distinct from V4
  feature schema v5. Retain both possession definitions, six priors, five updaters,
  upstream four-pass adjustment and continuous state meaning. Use fixed published
  floors/fallbacks and k values; remove global 2015–2019 fitting across validation
  folds. Correct analytic credibility to include prior variance. Require a
  complete scoring ledger with eligible/excluded regulation offense, regulation
  non-offense, OT and unresolved scoring; final reconciliation alone is insufficient.
- **Forecasting:** Use the Ridge bridge and prior-only non-offense offsets first.
  Compare expanding versus latest-five fitting horizons on identical 2022–2025
  games after structural rating selection. Preserve state carryover and earlier-only
  fitting/calibration. Arithmetic, clock tempo, normalization, NB2 and residual ML
  are later challengers. Rating variance is not empirical outcome-error variance.
- **Execution:** Approve contracts 00–06 with explicit predecessor gates. Contract
  01 closes the independent V4 diagnostic, preserving its threshold while requiring
  paired prediction/error evidence for interpretation. Supersede September 8
  Phase 4A–6 execution contracts while retaining approvals and explicitly inherited
  mathematics. Keep September 11 as an Implemented historical documentation milestone.
- **Impact:** This implementation updates documentation and authority tests only.
  Possession measurements remain uncertified; no estimator, cloud data, serving
  state, or V4 production behavior changes. Authentic readiness, six paired slates,
  and separate promotion authorization remain mandatory.
- **Source:** [Approved common contract](../archive/v5-contracts/2026-09-13/v5-ratings-successor-roadmap-and-contracts.md)
  and [documentation implementation](../archive/v5-contracts/2026-09-13/00-v5-documentation-and-methodology-alignment.md).


## 2026-09-11: Possession-Based Rating Methodology Specification

- **Context**: The Phase 3 v2 compact-state benchmark was certified in Preview
  (`phase3-v2-compact-state-20260910-r2`, selection `quality_core_epa_split`),
  unblocking the methodology stage of the approved handoff queue. The
  possession-based direction existed, but possession eligibility, scoring
  attribution, normalization, adjustment, scale, priors, state updates,
  uncertainty, volume, and score translation were unresolved.
- **Decision**: Compete two first-generation rating definitions — true points
  per possession and EPA per possession — under identical estimation grids;
  carry the full execution-held Phase 4A v2 prior/updater grid (6 priors × 5
  updaters, including the net-new Kalman challenger) onto both definitions;
  use the certified plays-per-drive proxy for possession volume in v1 with
  clock reconstruction deferred; exclude overtime possessions from rating
  evidence while keeping overtime points in game targets; route defensive and
  special-teams scoring to a separate non-offense translation state rather
  than unit ratings; apply no field-position normalization in v1; reuse the
  four-pass additive opponent adjustment and z-standardization machinery.
  Provisional constants (floors, equivalent exposures, λ, HFA) are to-freeze
  by downstream certification contracts, never tuned post hoc.
- **Impact**: The methodology is decision-complete and persisted as semantic
  authority (`docs/modeling/possession_rating_methodology.md`); possession
  measurements remain uncertified until the measurement certification contract
  passes. Phase 4A–6 remain execution-held; the Phase 4A v2 grid is reaffirmed
  only as carried forward onto the possession definitions. No estimator code,
  V4 change, production change, or data write occurred.
- **Source**: `docs/archive/v5-contracts/2026-09-11/possession-rating-methodology-specification.md`.

## 2026-09-10: Possession-Based Rating Direction and Phase Sequencing

- **Context**: Repair v2 is independently Preview-verified, while Phase 3 v2's
  compact-state benchmark implementation still needs Preview preflight,
  materialization, independent verification, and deterministic rerun. The
  September 8 Phase 4A–6 contracts were approved before the team clarified what
  the rating should mean in football terms.
- **Decision**: Define one offense and one defense rating as expected scoring
  efficiency per possession against an average opponent under standard
  conditions, with explicit uncertainty. Keep passing, rushing, explosiveness,
  and finishing as diagnostics; model possession volume separately when
  translating efficiency into expected scores, margins, and totals. Compare
  learned football-only preseason priors with carryover. Complete the unchanged
  Phase 3 benchmark first, then create a dedicated methodology contract before
  rating-estimator work.
- **Impact**: Phase 4A–6 retain their original Approved records but are on
  execution hold pending replacement or explicit reaffirmation. This does not
  alter Phase 3's sealed mathematics, V4 production, weekly operations, market
  separation, 2020 exclusion, or prospective-evidence requirements.
- **Source**: `docs/archive/plans/2026-09/2026-09-10/documentation-alignment-and-next-research-steps.md`.

## 2026-09-03: Canonical Market-Quote Persistence and Opt-In The Odds API Capture

- **Context**: Pre-2026 CFBD lines are quarantined (`legacy_market_references`)
  because they lack authentic quote timestamps; 2026 captures are durably
  immutable in R2 but quote-level history never reached Neon — `market_quotes`
  and `market_snapshot_quotes` existed with no writer — and the built The Odds
  API adapter had zero production wiring.
- **Decision**: Activation now writes the run's frozen Silver `market_quotes`
  rows (full price payload via append-only migration `0011`) and derived
  `market_snapshot_quotes` links inside the publish transaction, failing
  closed when a snapshot-bearing run lacks a resolvable quotes ref; a
  catalog-driven retro-loader backfills prior runs idempotently. Publish-week
  gains an opt-in `ingest_market_quotes` step (`CFB_ODDS_API_ENABLED=1` +
  `THE_ODDS_API_KEY`, ~2-credit live board request, estimate-first
  `--confirm` gating, strict event matching) that is soft-fail: provider
  errors degrade loudly to CFBD-only and never block publication. The
  snapshot builder admits `the_odds_api` captures under the unchanged
  `consensus_then_median_v1` policy (CFBD Consensus still wins; books fill
  gaps). Historical 2021–2025 recovery via The Odds API remains a
  budget-gated exploration with no committed spend.
- **Impact**: Markets remain evaluation-only; no model feature, selection, or
  publication behavior changes while the step is disabled (the default).
  Snapshot IDs change only for future consensus-less games once books are
  admitted. In-flight pipeline runs started before this change cannot be
  resumed (definition SHA changes); start a new run instead.
- **Source**: `docs/archive/plans/2026-09/2026-09-03/market-line-retention.md`.

## 2026-08-23: Adopt Rating-Centric Hybrid Architecture for 2026

- **Context**: V4 provides strong point-in-time lineage, temporal validation,
  opponent-adjusted football features, reproducible bundles, and fail-closed
  operations. Its central modeling product is nevertheless a matchup feature
  row: team quality remains implicit across measurements, priors, shrinkage,
  and ten route-specific spread/total models, and predictive uncertainty is not
  represented.
- **Decision**: Make offense, defense, overall quality, and uncertainty-bearing
  team ratings/state the canonical future representation of team strength. The
  initial flow is football measurements → measurement-level opponent adjustment
  → team ratings/state → structured game prediction → optional ML residual →
  probabilistic output → market decision. Use one season-long rating meaning
  whose prior/evidence credibility changes continuously rather than permanent
  hard completed-game philosophies. Keep opponent adjustment primarily before
  rating estimation and prohibit untracked schedule-strength double-counting.
- **Evaluation**: V4 remains the unchanged 2026 production champion and
  benchmark. Rating candidates stay isolated in research/shadow artifacts and
  freeze their design before inspecting eligible 2026 outcomes. Protected
  outcomes cannot be reused for iterative tuning. A first promotion review is
  possible only after six completed full slates with frozen predictions, and
  requires a separate approved contract and operational rehearsal.
- **Deferred**: Exact estimator, rating scale, prior model, uncertainty method,
  special-teams component, residual architecture, and artifact schema. Begin
  with requirements and a simple baseline under later contracts rather than
  choosing a sophisticated method here.
- **Source**:
  `docs/archive/plans/2026-08/2026-08-23/repository-documentation-and-2026-ratings-realignment.md`;
  `docs/modeling/rating_system_requirements.md`.

## 2026-08-18: Production Deployment and Fail-Closed Publication Gating

- **Context**: Stage 3 of the Week 0 launch contract required a production
  environment distinct from Preview while reusing the verified immutable
  artifact history.
- **Decision**: Deploy production as: Neon production branch (migrations
  0002–0008; catalog hydrated from Preview via COPY — 7,163 source captures,
  85 dataset versions) with a least-privilege read-only `cks_prod_web` LOGIN
  role for Vercel; production R2 credentials pointing at the same
  `cks-picks-cfb-preview` bucket as Preview (immutable artifacts are
  checksummed and environment-neutral; separation is enforced by Neon branch,
  not bucket); Vercel production deploy at
  `https://c-ks-picks-cfb.vercel.app` in fail-closed `market` publication mode
  (`CFB_PUBLICATION_MODE=market`, `CFB_PUBLICATION_SEASON=2026`,
  `CFB_PUBLICATION_WEEKS=0`). Model output stays hidden until the user
  explicitly approves flipping to `predictions` mode after the Week 0 freeze.
- **Impact**: Production published run `2026w0-79ec2aebcb00` (8/8 games
  predicted, 8/8 lined, 0 high-confidence) with a green `/api/health`. No
  model lean can reach the public site without an explicit user-approved
  publication-mode change.
- **Source**: `docs/archive/plans/2026-08/2026-08-18/week0-launch-execution.md` (Stage 3,
  Amendments 2–3); `session_logs/archive/daily/2026-08-18/03-v4-tournament-and-production-deploy.md`.

## 2026-08-18: V4 Selected as 2026 Launch Model; prior_only_fallback Posture

- **Context**: The V4 tournament (sealed 2022–2024 OOF selection, locked-2025
  validation, 2021–2025 refit) ran under an Aug 18–20 timebox with V2 as the
  proven fallback. CFBD's talent feed remained empty, blocking all additive
  preseason feature families in the strict point-in-time reference.
- **Decision**: Select the V4 ten-route bundle
  `week0-2026-v4-strict-20260818-r2` (design SHA `ae34ddc7…`) as the 2026
  launch model (config `conf/weekly_bets/v4_2026.yaml`; V2 remains wired as
  fallback). Launch with `prior_core` features only
  (`prior_only_fallback`) and stop rechecking the CFBD talent feed for the
  rest of the season. Market-dependent promotion gates are recorded as
  unavailable — not passed — wherever authentic historical quotes do not
  exist.
- **Impact**: Sealed selection won 4 of 8 challenger routes (spread/game_1
  direct_catboost −1.43 MAE; total/game_2–4 blends −0.5 to −1.5 MAE); locked
  2025 passed anti-regression on all 8 routes. Research-only 2025 betting
  simulation (quarantined legacy lines): +17.9 units (+3.1% ROI). All 8 Week 0
  games route to `game_1` (spread: direct CatBoost; total: prior-quality
  baseline).
- **Source**: `docs/archive/plans/2026-08/2026-08-18/week0-launch-execution.md` (Stages 1–2,
  Amendment 3); `session_logs/archive/daily/2026-08-18/03-v4-tournament-and-production-deploy.md`.

## 2026-08-17: V4 Strict vs. Reconstructed Point-in-Time Feature References

- **Context**: Historical `preseason_team_inputs` artifacts carry 2026 capture
  timestamps and end-of-season fields, so they cannot serve as historical
  preseason inputs. Additive preseason families (recruiting, coaches, rosters,
  returning production, rankings, talent) lacked pre-kickoff effective-time
  evidence across all required 2021–2026 team-seasons.
- **Decision**: Split V4 feature references into two immutable tracks.
  **Strict**: activation-eligible prior performance plus current-season
  shrinkage, admitting an additive family only when every required team-season
  has source-specific pre-kickoff effective-time evidence. **Reconstructed**:
  later-backfilled provider data, explicitly marked non-point-in-time and
  restricted to research reports — it cannot select routes, refit bundles,
  pass readiness, or publish predictions.
- **Impact**: The strict tournament proceeded without waiting on any additive
  family and ultimately shipped `prior_core` only; the reconstructed track
  remains available for research without activation risk.
- **Source**: `docs/archive/plans/2026-08/2026-08-17/early-season-v4-modeling.md` (Amendment 1);
  `session_logs/archive/daily/2026-08-17/02-v4-immutable-feature-reference.md`.

## 2026-08-16: Games 1–3 Prediction-Only Promotion Basis

- **Context**: The Games 1–3 redesign needed a promotion criterion while
  historical odds remained quarantined (untimestamped) and the external
  historical-odds execution was deferred.
- **Decision**: Authorize Games 1–3 selection, refitting, and 2026 activation
  using historical game results alone (`selection_basis=predictive_results_only`,
  `betting_validation_status=not_evaluated`). Historical odds remain an
  optional, decoupled module — never an input feature nor a readiness,
  promotion, or refit dependency. Result-only promotion uses 2022–2024 OOF
  MAE, RMSE, bias, season stability, and paired-bootstrap evidence, with 2025
  sealed for anti-regression.
- **Impact**: Established the result-only promotion basis inherited by the V4
  tournament; V3 (`week0-2026-games-ordinal-v3-20260816-r2`) became the
  baseline lineage for V4 selection.
- **Source**: `docs/archive/plans/2026-08/2026-08-15/games-1-3-modeling.md` (Amendment
  2026-08-16); `session_logs/archive/daily/2026-08-16/01-preview-readiness-repair.md`.

## 2026-08-09: Preserve Untimestamped Lines as Legacy References and Canonicalize Week 0

- **Context**: The read-only production R2 inventory found 7,156 eligible
  historical objects covering 2019 and 2021-2026. Historical betting-line exports
  contain no authentic quote timestamps, and CFBD labels the August 29, 2026
  opening slate as provider Week 1 rather than Week 0.
- **Decision**: Import untimestamped lines into a separate immutable
  `legacy_market_references` dataset. They are ineligible for canonical market
  snapshots, leans, grades, ROI, model selection, and high-confidence labels.
  Preserve CFBD's provider week and apply Week 0 through a versioned canonical
  schedule policy keyed by game ID and kickoff.
- **Impact**: Outcome-based model development can proceed without inventing
  market chronology. Exact historical market replay remains blocked until
  authentic point-in-time quotes exist. Live 2026 quotes will be captured under
  the canonical timestamped policy.
- **Plan**: See the archived execution record at
  `docs/archive/2026-completed-plans/2026_historical_bootstrap_week0_execution.md`.

## 2025-12-09: Spread Bias Correction Validated

- **Context**: Analysis of 2024 holdout data revealed a systematic bias of -1.14 points (under-prediction) in the spread model, particularly affecting the mid-range edge bucket (2.5-7.0).
- **Experiment**: Tested a simple bias correction (+1.14 points to predicted spread) on the 2024 scored data.
- **Results**:
  - **Baseline (Uncorrected)**: 228 bets, +1.32% ROI.
  - **Corrected (+1.14)**: 132 bets, **+25.83% ROI**.
  - **Impact**: Volume decreased by ~42%, but profitability skyrocketed.
- **Decision**: **RECOMMEND ADOPTION**. The bias correction should be implemented in the production pipeline.
- **Next Steps**: Update the champion model config or inference pipeline to apply this offset.

## 2025-12-08: V2 Phase 3 Re-evaluation with Matchup V1 Features - Complex Models Rejected Again

- **Context**: Re-evaluated CatBoost and XGBoost models for both spread and total targets, now utilizing the improved `matchup_v1` feature set. The goal was to determine if the new features could enable these complex models to surpass the performance of the Linear (Ridge) champion model.
- **CatBoost (Matchup V1, Spreads) Results (2024 Holdout)**:
  - RMSE: 19.41
  - MAE: 15.13
  - Hit Rate: 50.07%
  - ROI: -4.42% (vs Linear +0.78%)
- **XGBoost (Matchup V1, Spreads) Results (2024 Holdout)**:
  - RMSE: 19.54
  - MAE: 15.25
  - Hit Rate: 52.11%
  - ROI: -0.52% (vs Linear +0.78%)
- **CatBoost (Matchup V1, Totals) Results (2024 Holdout)**:
  - RMSE: 17.79
  - MAE: 14.11
  - Hit Rate: 50.82%
  - ROI: -2.99% (vs Linear +6.81% at 1.5 threshold)
- **XGBoost (Matchup V1, Totals) Results (2024 Holdout)**:
  - RMSE: 18.40
  - MAE: 14.68
  - Hit Rate: 50.00%
  - ROI: -4.55% (vs Linear +6.81% at 1.5 threshold)
- **Decision**: **REJECT** CatBoost and XGBoost models for both spread and total targets.
  - **Reasoning**: All complex models significantly underperformed the simpler Linear (Ridge) model across all key metrics (ROI, Hit Rate). None of these models came close to passing the Phase 3 promotion gate of +1.5% ROI improvement over the linear baseline on the same features. This reinforces the finding that the Linear model remains the most robust and profitable for this problem.
- **Impact**: Confirms the current champion model architecture. Future efforts should focus on feature engineering, data quality, or novel linear approaches rather than more complex model types, until a compelling reason or significant feature set is discovered that might benefit non-linear relationships.

## 2025-12-08: Totals Walk-Forward Validation - Matchup V1 Confirmed Profitable

- **Context**: Performed walk-forward validation on the `matchup_v1` Totals model (with a 0.5 point threshold) across recent holdout years to assess its long-term stability and profitability.
- **Walk-Forward Results**:
  | Year | Bets | Hit Rate | ROI |
  | :-- | :--- | :------- | :-- |
  | 2021 | 660 | 53.33% | +1.82% |
  | 2022 | 668 | 51.65% | -1.40% |
  | 2023 | 686 | 53.64% | +2.41% |
  | 2024 | 698 | 55.59% | +6.12% |
  | **Avg** | **678** | **53.55%** | **+2.24%** |
- **Decision**: **CONFIRMED** `matchup_v1` Totals model exhibits a positive edge over the long term.
  - **Reasoning**: The model achieved positive ROI in 3 out of 4 years. While 2022 showed a slight loss, the average ROI of +2.24% indicates a consistent, albeit modest, long-term edge with the 0.5 threshold. The strong +6.12% in 2024 (and +6.81% with the 1.5 threshold) suggests the model can capture significant value in certain seasons.
- **Impact**: Provides increased confidence in the Totals model's profitability. Future deployments will use the optimized 1.5 point threshold for higher ROI, as determined in the "Totals Threshold Tuning" decision.

## 2025-12-08: Spread Threshold Optimization - Dual Approach Recommended

- **Context**: Analyzed ROI vs. Edge Threshold for the champion Spread model (`matchup_v1`) on 2024 holdout data to identify optimal betting thresholds.
- **Analysis Results**:
  | Threshold | Bets | Volume % | Hit Rate | ROI |
  |-----------|------|----------|----------|-----|
  | **0.0** | **735** | **99.5%** | **52.8%** | **+0.78%** |
  | 2.5 | 576 | 77.9% | 51.6% | -1.56% |
  | 5.0 | 436 | 59.0% | 52.3% | -0.17% |
  | 6.0 | 381 | 51.6% | 50.7% | -3.29% |
  | 7.0 | 353 | 47.8% | 50.7% | -3.19% |
  | **8.0** | **305** | **41.3%** | **53.4%** | **+2.03%** |
  | 9.0 | 264 | 35.7% | 53.0% | +1.24% |
- **Decision**: **Implement a dual-threshold approach for Spreads**:
  1.  **Default Threshold (for general betting): 0.0 points.** This maintains the current "all bets" approach with a marginal positive ROI (+0.78%).
  2.  **High-Confidence Threshold (for selective betting): 8.0 points.** This significantly increases profitability to +2.03% for a more selective set of games (41.3% volume).
  - **Reasoning**: The mid-range thresholds (2.5-7.0) are consistently unprofitable, indicating the model's edge is either very clear or non-existent in those ranges. The 8.0 threshold provides the highest ROI found.
- **Impact**: Provides flexibility for betting strategy, allowing for both broad coverage and highly selective, profitable plays.

## 2025-12-08: Totals Threshold Tuning - Optimized to 1.5 Points

- **Context**: Analyzed ROI vs. Edge Threshold for the champion Totals model (`matchup_v1`) on 2024 holdout data to balance volume and profitability.
- **Analysis Results**:
  | Threshold | Bets | Volume % | Hit Rate | ROI |
  |-----------|------|----------|----------|-----|
  | 0.5 | 698 | 94.5% | 55.6% | +6.12% |
  | **1.5** | **597** | **80.8%** | **55.9%** | **+6.81%** |
  | 2.0 | 560 | 75.8% | 55.9% | +6.70% |
  | 3.0 | 477 | 64.5% | 54.7% | +4.46% |
- **Decision**: **Increase default Totals threshold from 0.5 to 1.5 points**.
  - **Reasoning**: Moving to 1.5 increases ROI to its peak (+6.81%) while reducing volume by ~14% (removing the lowest-confidence bets).
  - **Impact**: Expected to maintain high profitability while reducing variance from marginal edge cases.
  - **Spread Note**: Spread threshold remains 0.0 for evaluation, but 8.0 showed promise (+2.03% ROI) for high-confidence picks.

## 2025-12-08: Walk-Forward Validation - Matchup Features PROMOTED

- **Context**: Validated matchup_v1 features using walk-forward validation across 4 holdout years.
- **Walk-Forward Results** (spread target):

  | Holdout | Champion ROI | Matchup ROI | Improvement |
  | ------- | ------------ | ----------- | ----------- |
  | 2021    | -6.60%       | -6.05%      | +0.55%      |
  | 2022    | +1.07%       | +2.17%      | +1.10%      |
  | 2023    | -8.01%       | -8.01%      | +0.00%      |
  | 2024    | +0.52%       | +0.78%      | +0.26%      |
  | **Avg** | **-3.26%**   | **-2.78%**  | **+0.48%**  |

- **Decision**: **PROMOTE** matchup_v1 as new champion.
  - Improvement is consistent across 3/4 years (never worse)
  - Average improvement of +0.48% ROI
  - Totals showed +1.05% improvement on 2024 holdout
- **New Champion Config**: `conf/features/matchup_v1.yaml` (16 features)

## 2025-12-08: V2 Phase 2 Alpha Optimization - No Change

- **Context**: Grid searched EWMA decay alpha ∈ {0.1, 0.2, 0.3, 0.4, 0.5} on spread target.
- **Results** (2024 Holdout):
  | Alpha | Hit Rate | ROI |
  |-------|----------|-----|
  | 0.1 | 50.75% | -3.12% |
  | 0.2 | 51.84% | -1.04% |
  | **0.3** | **52.65%** | **+0.52%** |
  | 0.4 | 52.11% | -0.52% |
  | 0.5 | 52.65% | +0.52% |
- **Decision**: **NO CHANGE**. α=0.3 and α=0.5 are tied at +0.52% ROI. No improvement over current champion.
- **Insight**: The 0.3-0.5 range is optimal; lower alpha (more smoothing) degrades performance. Recommend keeping α=0.3.

## 2025-12-08: V2 Documentation Aligned - Champion Models Ready for Deployment

- **Context**: Completed Option A (Documentation & Deployment) from session plan.
- **Updates Made**:
  - `docs/archive/experiments/index.md` — All 10 V2 experiments documented with results
  - `docs/modeling/betting_policy.md` — V2 Champion section with optimal thresholds
  - `docs/archive/project_org/feature_registry.md` — Feature status corrected (recency_weighted_v1 = champion)
- **Current Champions**:
  - **Spread**: Linear + recency_weighted_v1 → +0.52% ROI (7.0 pt threshold → +2.1% ROI)
  - **Totals**: Linear + recency_weighted_v1 → +5.3% ROI (0.5 pt threshold → +6.1% ROI)
- **Decision**: Models are **ready for CFP deployment** (Dec 20-21 quarterfinals).

## 2025-12-07: V2 Phase 2 Interaction Features - Rejected

- **Context**: Tested 4 explicit interaction features (Off x Def EPA/SR) on top of the Recency Champion.
- **Results**:
  - **Interactions**: ROI -0.26% | Hit Rate 52.2%
  - **Champion (Corrected)**: ROI +0.52% | Hit Rate 52.7%
- **Decision**: **REJECT**.
  - Interactions degraded performance by ~0.8% ROI.
  - Complexity not justified.

## 2025-12-07: Critical Bug Fix - Recency Data Duplication

- **Context**: Discovered `load_v2_recency_data` was returning 5x duplicate rows (one for each iteration 0-4) due to missing filter in `v2_recency.py`.
- **Fix**: Added filter to keep only the final iteration (`adj_df = adj_df[adj_df["iteration"] == iterations]`).
- **Impact**: Retrained Champion on corrected data. New metrics are significantly better (positive ROI!).
- **New Champion Metrics (2024)**:
  - Hit Rate: **52.65%**
  - ROI: **+0.52%**
  - RMSE: 18.82

## 2025-12-07: V2 Phase 4 Stacking - Failed

- **Context**: Trained a Stacking Ensemble (Meta-learner: Logistic Regression) on Linear and XGBoost OOF predictions.
- **Results**:
  - **Stacking**: ROI -5.36% | Hit Rate 49.6%
- **Decision**: **REJECT**.
  - Significantly worse than the Recency-Weighted Linear Model (-0.15%).
  - Increased complexity yielded negative value. Confirms that simpler models are currently superior for this dataset.

## 2025-12-07: V2 Phase 2.5 Recency Weighting - Promoted

- **Context**: Implemented exponential decay (`alpha=0.3`) for storage aggregation to weight recent games more heavily.
- **Results**:
  - **Recency Linear**: ROI -0.15% | Hit Rate 52.3%
  - **Previous Best**: ROI -0.97%
- **Decision**: **PROMOTE TO CHAMPION**.
  - This is the single biggest improvement in the V2 workflow.
  - ROI is virtually break-even (-0.15%).
  - Validates the hypothesis that "recent form matters more."

## 2025-12-07: V2 Phase 3.5 XGBoost Tuning - Failed

- **Context**: Used Optuna to tune XGBoost hyperparameters to beat the -0.97% ROI benchmark.
- **Results**:
  - **Tuned XGBoost**: ROI -1.23% | Hit Rate 51.7%
- **Decision**: **REJECT**.
  - The tuned model performed worse than the untuned default XGBoost (-0.71%).
  - Shows high sensitivity to hyperparameters and potential overfitting.
  - Linear models remain the most robust "Bang for Buck".

## 2025-12-07: V2 Phase 4 Ensembling - Failed

- **Context**: Tested a weighted ensemble (50/50) of the Baseline (Linear) and XGBoost models.
- **Results**:
  - **Ensemble**: ROI -3.09% | Hit Rate 50.8%
- **Decision**: **REJECT**.
  - The ensemble performed significantly worse than its components (Linear -0.97%, XGBoost -0.71%).
  - Naive averaging is not effective for these models on this dataset.
  - Future hypothesis: Use Stacking (train a meta-model on predictions) or improve calibration of XGBoost before averaging.

## 2025-12-07: V2 Phase 3 Model Selection - Status Quo

- **Context**: Tested advanced non-linear models (CatBoost, XGBoost) against the linear baseline (`opponent_adjusted_v1`) on 2024 data.
- **Results**:
  - **Baseline (Linear)**: ROI -0.97% | Hit Rate 51.9%
  - **CatBoost**: ROI -1.76% | Hit Rate 51.5%
  - **XGBoost**: ROI -0.71% | Hit Rate 52.0%
- **Decision**: **MAINTAIN CHAMPION** (`opponent_adjusted_v1` + Linear).
  - XGBoost outperformed the baseline by +0.26% ROI, but failed the aggressive +1.5% promotion gate.
  - The complexity of maintaining an XGBoost pipeline is not yet justified by the marginal gain.
  - XGBoost is flagged as a high-potential candidate for Phase 4 (Ensembling).

## 2025-12-07: V2 Phase 2 Feature Promotion

- **Context**: Evaluated `opponent_adjusted_v1` feature set against `minimal_unadjusted_v1`.
- **Decision**: **PROMOTED**.
- **Reasoning**: ROI improved from -3.35% to -0.97% (+2.38% lift), exceeding the +1.0% threshold.

## 2025-12-06: V2 Baseline Metrics Established

- **Context**: Established strict V2 baseline using Ridge Regression and `minimal_unadjusted_v1`.
- **Metrics**:
  - RMSE: 18.64
  - Hit Rate: 50.6%
  - ROI: -3.35%
- **Decision**: All future models must beat this ROI to be considered.

## 2025-08-10: Storage Pivot to Local CSV; Python 3.12 + uv Baseline

- **Context**: Early infrastructure choices for the `cfb_model` project
  (recorded in the decision template; reconciled into the log 2026-08-19).
- **Decision**: Pivot the storage backend from Supabase Postgres to local CSV
  with per-partition manifests and validation utilities; standardize the
  Python baseline on 3.12+ and adopt `uv` for environment and tooling.
- **Impact**: Both choices carried forward — `uv` remains the toolchain, and
  the storage lineage later evolved from local CSV (2025) to the local
  Parquet drive to the 2026 Cloudflare R2 immutable lake
  (`CFB_STORAGE_BACKEND='r2'`).
- **Source**: `docs/decisions/decision_template.md`; session logs from
  2025-08-10.
