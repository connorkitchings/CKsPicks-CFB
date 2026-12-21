# V6 Phase F readiness review (2026-12-21, session 06)

> **Status (2026-12-21):** Read-only point-in-time input. Decisions D1, D2, D4 and D5 are held, not registered; amendments 25 to 28 and the 443-game mask are not registered. D6's accidental exposure disclosure is an established fact whose formal research registration is deferred. What happens next is owned by Phases 2 and 3 of the [project roadmap](../../planning/project-roadmap.md).

Status: review only. Nothing was scored, declared, pushed, or read from Production, Preview or R2. No amendment is registered; the protocol, its yaml mirror, the 445-game population and every pinned hash are unchanged. The only code change is the Production readback tool's target verification (synthetic tests only; the tool was not run).

Builds on the [provenance remediation contract](v6-provenance-identity-remediation-contract.md) and its results; the gate v2 state is unchanged at 189 of 445 games proven, declaration blocked.

## Disclosures

- Searches were outcome-filtered (identifiers, kickoff times, release ids, hashes). No Week 7 to 15 game result was sought.
- **Exposure that was not planned.** A `grep` of `docs/status.md` for the live release id printed two long lines. They contain: the Week 15 game's final score; the V5 final regular-season record (spread and total, as published on the site); and several cumulative V5 spread and total records through Weeks 8 to 10. These are results of the incumbent V5 on games inside the 445-game population. No candidate result, no per-game Week 7 to 14 result, and no grade of any V6 forecast was seen. The owner should decide whether this exposure needs an entry alongside amendment 22's Weeks 0 to 6 disclosure (decision D6). The exposure cannot be undone and does not change any frozen artifact.

## Invariants (start and end of session)

Checked read-only against the lab root `/Users/connorkitchings/cfb_ratings_lab_v6/output` (not the external drive): ledger `offseason_2027_v1` has 13 entries, chain recomputed, head `44a22a3d…`; game forecast parquet `5f9fc3f6…`, team forecast parquet `a14b4e58…`; fit manifests `68867e9c…` and `c52287d1…`; inputs manifest `edda1b11…`; protocol yaml `3a059203…` and Markdown `33e40767…` equal the pinned constants; no `ratings-lab/v1/phase-f/` directory. The external data drive (`CFB_MODEL_DATA_ROOT`) is not mounted.

## F1. Why the Production history read was empty

The read returned nothing because the rows were deleted, not because of permissions or a wrong database.

- The 2026-12-07 prune deleted Production history rows 1 to 13 (`DELETE FROM season_release_history WHERE release_id = ANY(deleted) OR prior_release_id = ANY(deleted)`), exported in `session_logs/2026-12-07/01-neon-release-prune-export.json`.
- The 2026-12-13 prune deleted rows 14 and 15 (exported to the gitignored `artifacts/season/2026/prune-2026-12-13/production/season_release_history.csv`).
- The old tool verified its target by requiring rows 1 to 15 with their retained readback hashes, so it aborted on every run. That is a tool design defect.

**Fix (this session).** `scripts/research/phase_f_production_readback.py` now verifies identity before any history or prediction query: read-only transaction; `session_user = current_user = cks_prod_pipeline`; `assert_v5_database_environment(cur, "production")`; allowlisted columns present; exactly one active release equal to the pinned anchor `production-season-2026-85c47f754f2351405181a679`; and the latest history row for that release carrying the pinned activation readback `256538df673c42e9f6d5b7103cd8abc4dc87a7e8f835c9a1fff5cfed79fb5d14` (from the [Production activation results](../2026-12-09/cfbfastr-epa-adoption.md#production-activation-results)). The investigated facts (minimum activation id above 15, surviving retained rows, the predicted rows 16 and 17) are now reported in a `findings` block and never gate the run. Anchors can be overridden with `--anchor-release-id` and `--anchor-readback-sha256`.

Known limit: the pinned anchor `85c47f75` is not in the tool's approved set (`98cfabfd`, `49d16064`), so a real run stops at the approval gate (status 3) after verification and findings. Fetching prediction columns for the approved releases needs the approved set widened to include the serving release or a separate run; this is part of D5.

**Week 15 by inference.** The 2026-12-13 preflight shows Production `history_total = 4` with exactly five releases (`c660d8c8`, `8b2ab3d1`, `98cfabfd`, `49d16064`, `82cd9df4`). With rows 14 and 15 known, two rows remain: `98cfabfd` to `49d16064` (2026-12-07, close run `47844235157`) and `49d16064` to `82cd9df4` (2026-12-13, final close run `49066684524`). No rollback fits between activation 15 and the 12-13 prune. Week 15's kickoff (2026-12-12 20:00Z) lies inside the `49d16064` window. Its Production readback should equal the Preview activation 23 readback `31dbf39c…` by code (`_preview_proof`, `src/cks_picks_cfb/season/release.py:798-845`).

Amendment 24 requires activation times from Production `season_release_history`, so the inference identifies the release but does not satisfy the rule.

**Smallest diagnostic (D5).** One read-only statement through the restricted role in a `READ ONLY` transaction: `SELECT activation_id, prior_release_id, release_id, action, readback_sha256, created_at FROM season_release_history WHERE environment='production' ORDER BY activation_id`. Prediction, recorded before the read: minimum id 16; row 16 `98cfabfd` to `49d16064` (2026-12-07, readback `31dbf39c…`); row 17 `49d16064` to `82cd9df4` (2026-12-13); then the EPA activation. Optionally the same session adds prediction columns (no outcome columns exist in `season_release_predictions`) for `98cfabfd` and `49d16064`, lifting Weeks 14 and 15 to tier 1.

## F2. Week 7: four games not covered

Evidence: `session_logs/2026-10-14/02-season-operations-implementation.md` (owner-run Production publish) and `docs/plans/2026-10-08/02-repair-track-certification-and-closure.md:376`.

- `401871067` (kickoff 2026-10-13 23:00Z) and `401871053` (2026-10-14 00:00Z) kicked off before any Week 7 forecast existed. The display-only legacy run (`as_of` 2026-10-14T14:42:04Z) omitted them. No served V5 forecast exists or can exist. Under amendment 24 they are `UNCOVERED` with no exception, so they block the declaration permanently unless the population changes (D1).
- `401871054` (2026-10-14 23:30Z) and `401871068` (2026-10-15 00:00Z) were served by the legacy Production run `production-2026w7-v5repair-20261014-w7-f460617dbb22` (published 2026-10-14, 57 predictions; replaced at 02:09Z on 2026-10-15 by `d0272a48`, after both kickoffs). Amendment 24's comparator covers only `season_release_history`, so they need a comparator clarification plus the CSV bytes (D2).

### Website cutover bound (local evidence only)

Question: could any game of the 55 covered by `d0272a48` have been displayed from the legacy run?

- `d0272a48` was activated at 2026-10-15T02:09Z (Stage 4 log, `session_logs/2026-10-14/08-stage4-production-migration-and-cutover.md`).
- The web release-context reader (`367e4a76`, 2026-10-14 13:52 ET) and the release schema (`4ab518d1`) first appear on `main` in local merge `1fd3afca` at 2026-10-14T22:14:14-04:00 (2026-10-15T02:14:14Z). Earlier `main` merges (`4a525f73`, `b171e6c4`) do not contain them. The remaining merge, PR #7 `baf6b1b8` at 2026-10-14T23:31:58-04:00 (2026-10-15T03:31:58Z), also contains them.
- Push and Vercel deployment times are not recorded locally. Bound: the public site read release tables no earlier than 2026-10-15T02:14Z and, assuming a deploy within hours of the PR #7 merge, no later than about 2026-10-15T04:00Z.
- Week 7 kickoffs between 2026-10-15T02:09Z and 03:32Z: none (by id: none). The first Week 7 kickoffs after the bound are `401862800`, `401869950` and `401860923`, all at or after 2026-10-15T23:30Z. They could have been shown from the legacy run only if the deployment lagged by more than about 20 hours, for which there is no evidence.
- Uncertainty: a deployment-time record (Vercel or GitHub) was not consulted by design. Comparing the legacy CSV with the `d0272a48` Week 7 rows would settle this with the same bytes needed for D2.

## F3. Weeks 9 to 12 recovery: 30 R2 objects

From `evidence/rebuild-inventory-2026-12-21.json` (`a5b6d482…`). Four releases: `923f3c7b` (Week 9, code `84e749ef`), `3921681d` (Week 10, `50a78c6f`), `5d50a63e` (Week 11, `e613add3`), `06917363` (Week 12, `5fb66530`).

| Group | Objects | Notes |
|---|---|---|
| Per release, four times | `byplay`, `drives`, `finals`, `market_quotes`, `reconciliation`, `schedule` (`venue_games`) | 24 objects; URI and SHA-256 per object in the inventory `revision_pins` |
| Week 12 only | `historical_lines` (`market_quotes/version=69fe880a…`, `50dc7741…`) | 1 |
| Shared | `teams` (`b02787de…`), `venues` (`338f3e65…`) | 2 |
| Shared model pins | `terminal` (`4dfdbbe3…`), `historical_population` (`e35f6792…`), `historical_events` (`fda63e79…`) under `rebuild/6a/6a-rebuild-w6-20261012-r2/` | 3 |

Present and verified: `bridge`, `priors`, the exceptions file, manifests, code commits, `as_of` values. The digest is reproducible in principle (`created_at` comes from cutoffs; `season_release_predictions` has no outcome columns).

Correction to the inventory's outcome classification: only `finals` is marked outcome-bearing, but `byplay`, `drives`, `reconciliation` and the Silver `games` schedule also carry completed-game scoring for Weeks 7 to N-1, which are in the evaluation population. All 30 objects are handled as sealed.

## F4. Prior-weeks-only historical input policy (design; needs approval and registration before any rebuild)

1. **Faithful, not filtered.** Each release is rebuilt from exactly its pinned bytes at its `code_sha` with its locked dependencies (`uv.lock` at that commit). Inputs are never trimmed; trimming would break digest reproduction.
2. **Point-in-time availability, fail closed.** Inside the sealed process and before computing, every input row must have been available by the release's registered forecast cutoff (`pre_week_cutoffs[N]` in its revision manifest) and its `as_of`: each pin's capture or version stamp (Bronze `captured_at`, Silver version build time, market quote `captured_at`) is at or before the cutoff; every completed-game row is from a week before N with kickoff before the cutoff; market quotes have `captured_at` at or before the cutoff. A row with no stamp, or a later one, is a violation. On violation, abort and report only `violation=true`, the check name and a count.
3. **Researcher blindness.** Only a sealed subprocess opens the pins. Its only outputs are rebuilt `season_release_predictions` rows (schema allowlist, no outcome columns), the recomputed digest, pass or fail booleans and counts. Grading is never called (the existing grading spy raises). Exceptions are sanitized (no row repr). stdout and stderr go to a sealed file and are never printed. The orchestrating agent sees only the digest comparison.
4. **Minimum disclosure.** Only Week N rows (the comparator week) leave the sealed directory, for the 1e-9 parity check; completed-week replay rows are hashed only.
5. **Failure classes.** Each release run ends in exactly one class:
   - `INFRA_FAILURE`: missing or hash-mismatched input, environment or dependency error, timeout; no digest computed. One rerun is allowed only after the infrastructure cause is fixed and recorded, with inputs and code unchanged.
   - `PIT_VIOLATION`: the availability check failed. Terminal.
   - `DIGEST_MISMATCH`: the digest was computed and differs from the authenticated one. Terminal; no retry or alternative digest.
   - `PASS`.

   Anything other than `PASS` leaves that release's games unproven, and failed verification blocks the declaration. Any change of population or claim afterwards needs a separate prospective owner decision (D4b) recorded before any rebuild runs. Receipts are kept for every run.
6. Codex hash-verifies on delivery and never opens the bytes. Fetch and rebuild logs contain no data values.

## F5. Path to declaration

Blockers after F1 to F3: Week 15 (1 game; one authorized read), Week 7 (4 games; protocol decision plus bytes), Weeks 9 to 12 (251 games; R2 recovery, policy, rebuild). Under amendment 24 the two never-served Week 7 games make 445 of 445 impossible, so a prospective owner decision is required whatever else happens.

### Evidence matrix

| Week | Games | Comparator | Tier now | Path to proven |
|---|---|---|---|---|
| 7 | 55 | `d0272a48` | 2 | none needed |
| 7 | 2 (`401871054`, `401871068`) | legacy run `…f460617dbb22` (outside amendment 24) | UNCOVERED | D2 clarification plus CSV bytes |
| 7 | 2 (`401871067`, `401871053`) | none ever served | UNCOVERED (structural) | D1 only |
| 8 | 56 | `12515832` | 2 | none needed |
| 9 to 12 | 251 | `923f3c7b`, `3921681d`, `5d50a63e`, `06917363` | metadata only | D3, D4 then tier 3 rebuild |
| 13 | 69 | `8b2ab3d1` | 1 | none needed |
| 14 | 9 | `98cfabfd` | 2 | optional tier 1 via D5 |
| 15 | 1 (`401862844`) | `49d16064` (inferred, F1) | UNCOVERED (timestamp source) | D5 |

### Owner decisions

- **D1** The two never-served Week 7 games: register a prospective population correction to 443, recorded before outcomes, same pattern as amendment 23 (recommended; draft below), or accept a permanently blocked declaration.
- **D2** The two legacy-served Week 7 games: register a comparator clarification that admits the legacy Production publication with tier rules equivalent to tiers 1 to 3, and authorize retrieval of `predictions.csv` `f460617d…` (mount the drive, or Codex fetches from Production R2). Otherwise treat them like D1 (441 games). Not drafted here.
- **D3** Authorize Codex's sealed retrieval of the 30 R2 objects.
- **D4** (a) Approve and register the F4 policy. (b) Pre-register the fallback if a Weeks 9 to 12 release fails its digest: blocked declaration, or a prospective restriction to proven weeks. Not drafted here.
- **D5** Authorize the single Production read in F1 (history, plus optional prediction columns for `98cfabfd` and `49d16064`, and a decision on widening the tool's approved set).
- **D6** Rule on the exposure disclosed above (V5 aggregate records and the Week 15 score seen via `docs/status.md`).

## Draft only: D1 population correction to 443 (UNREGISTERED)

> ### Amendment (DRAFT, NOT REGISTERED): Phase F population correction to 443
>
> Source: [Phase F readiness review](v6-phase-f-readiness-review.md#f2-week-7-four-games-not-covered). Previous state, revised state. No numeric threshold changes. Amendment 23's recorded counts are not edited. `protocol.yaml` would mirror the key `phase_f_population_correction_2`. **To be registered before any 2026 outcome is accessed for any Phase F candidate.**
>
> - **Population correction (prospective).** Previous: 445 FBS-vs-FBS games, Weeks 7 to 15: 59, 56, 56, 62, 67, 66, 69, 9, 1. Revised: **443** games: 57, 56, 56, 62, 67, 66, 69, 9, 1. Games `401871067` (kickoff 2026-10-13T23:00Z) and `401871053` (2026-10-14T00:00Z) are excluded: both kicked off before any Week 7 forecast existed, the display-only legacy run omitted them, and no V5 forecast was ever served for them, so amendment 24's served-forecast comparator cannot be satisfied and none could have been served at their kickoff. Every population-dependent count in the Phase F machinery uses 443 from this amendment on.
> - **Why it is not a loosening:** it removes games on the basis of serving facts known before any outcome is accessed, by identifier and kickoff time only; no result was consulted; thresholds, the comparator rule, tiers and adoption restrictions are unchanged.
> - Disclosures: the two games are excluded because they cannot be proven, not because of how either forecast performed; the exclusion was decided without outcome access. See the exposure disclosure in the review (D6).

## Codex handoff

### A. The 30 R2 objects (sealed)

Source of truth: `docs/plans/2026-12-21/evidence/rebuild-inventory-2026-12-21.json`, `releases.<short id>.revision_pins`, `model_pins`, `market`. Each object's URI and SHA-256 are listed there; do not retype them from this note.

- Per release (`923f3c7b`, `3921681d`, `5d50a63e`, `06917363`): `byplay`, `drives`, `finals`, `market_quotes`, `reconciliation`, `schedule`. Week 12 additionally `historical_lines`. Shared: `teams`, `venues`. Shared model pins: `terminal`, `historical_population`, `historical_events` (all three under `rebuild/6a/6a-rebuild-w6-20261012-r2/`). Consumer release: the release whose pin list names the object.
- Handling: all 30 are sealed (see correction in F3). Fetch by URI into a sealed lab directory, never open, never print.
- Receipt per object: URI, size in bytes, SHA-256 (must equal the inventory value), etag, fetch time. A hash mismatch is `INFRA_FAILURE`.
- Also needed: each release commit's `uv.lock` (in git at `84e749ef`, `50a78c6f`, `e613add3`, `5fb66530`).

### B. Legacy Week 7 prediction CSV (D2 and the cutover check)

- Run: `production-2026w7-v5repair-20261014-w7-f460617dbb22`. Authorization row record `717dbd96…` (full: `717dbd96696295f042ab4d6ffac8db3e5e5f3a90c3eafe721818a994f79b5ac7`, for the Preview row `preview-2026w7-v5repair-…`).
- Objects staged to Production R2 by `stage_v5_artifacts.py --predictions-only`: `predictions.csv` (SHA-256 prefix `f460617d…`, full hash **unresolved locally**) and `manifest.json` (hash unresolved). Staging receipts: dry-run `b06b6e83…`, apply `eb95958c…` (full hashes and R2 keys **unresolved**; the staging script is not in this checkout).
- Serving manifest `5ca2e5cb27929d055aae2434908de42c4e5c9612935f085631b779c5b1d178ba` (57 games, 4 unlined); verifier receipt `46d4d57e49864fcfebda5bec2b6e87be1d747c43cedc950d183ec035609d22bf`; packet `012b9dde911bcaf7ae1d3cc4f0ba50f0e0c36787d4164b08f6234ff4da3785bd`.
- Probable location: the external drive's 2026-10-14 display-only run output (not mounted; unverified), or Production R2 under the run's id. Deliver unopened with the same receipt fields.

## Pointers and sources

Local files read (SHA-256 prefix, 12 hex): `session_logs/2026-12-07/01-neon-release-prune.md` `e5a5dca780f5`; `session_logs/2026-12-07/01-neon-release-prune-export.json` `3d2fe325c3ac`; `session_logs/2026-10-14/02-season-operations-implementation.md` `f5bc7026cc41`; `session_logs/2026-10-14/08-stage4-production-migration-and-cutover.md` `ae72c95e2816`; `docs/plans/2026-10-08/02-repair-track-certification-and-closure.md` `fe763143a704`; `docs/plans/2026-12-09/cfbfastr-epa-adoption.md` `3df04a010dbb`; `docs/status.md` `c93b8a72bb3d`; `session_logs/2026-12-21/05-v6-provenance-identity-remediation-implementation.md` `421f5a069af2`; `evidence/rebuild-inventory-2026-12-21.json` `a5b6d4828f11`; `evidence/served-parity-gate-v2-2026-12-21.json` `0d753a823f19`; `evidence/production-readback-2026-12-21.json` `cf6d97895e38`; `src/cks_picks_cfb/season/release.py` `4c0cb52870b4`; `src/cks_picks_cfb/season/database_role.py` `528ee7d2348e`; `conf/research/offseason_2027/protocol.yaml` `3a0592039da2`; `docs/plans/2026-11-12/02-offseason-research-protocol.md` `33e40767e345`. Git history of `web/` and `main` merge times were read from local refs.
