# cfbfastR EPA adoption: descriptive aggregation, serving and migration (EPA increments 6–10)

- **Status:** Approved. Next gate: EPA Increment 6.
- **Created:** 2026-12-09
- **Planner:** Sol
- **Approval source:** Owner, 2026-12-09, acceptance of revision 2 of this plan
- **Predecessor:** [pilot contract](../2026-12-08/cfbfastr-epa-pilot.md) (Increments 1–5 and the [decision gate](../2026-12-08/cfbfastr-epa-pilot.md#decision-gate), commit `0a070375`)
- **Implementation log:** `session_logs/2026-12-09/04-epa-adoption-plan.md` (this plan); one log per increment
- **Commit policy:** Separate plan commit before implementation; each increment commits on local `dev` as its tasks complete. Nothing is pushed before the verified December 13 final close and the owner's push instruction.

## Goal and acceptance

**Problem.** The pilot proved a pure-Python cfbfastR EPA per play (`byplay_epa_v1`) and approved the complete-possession policy: a possession's plays count only when every eligible play in it has a value. Nothing yet turns those play values into possession, team-game or team-season measures, adjusts them for opponent and venue, or serves them. The website and releases still show CFBD PPA.

**Outcome.** Descriptive EPA replaces PPA in newly published surfaces through a new frozen projection set. PPA stays in the lake for lineage, and older releases keep PPA labels.

**Owner choices.**
- **Serving:** a new frozen projection set in which EPA replaces PPA.
- **Seasons:** 2021 in the lab for Increments 6–8; the 2026 rebuild for serving.
- **Labels:** "EPA/play" and "EPA/poss".
- **Approved policy:** complete possessions. Carried forward from the decision gate: offense-relative field-position validation, and keyed scoring, fumble and possession reconciliation against the possession ledger.

**Acceptance (all required).** The program completion criteria from the [pilot roadmap](../2026-12-08/cfbfastr-epa-pilot.md#adoption-roadmap-increments-610-outline-only), plus:
1. Possession, team-game and team-season EPA under the approved policy, with eligible, valued and retained play counts and complete, incomplete and zero-eligible possession counts.
2. A validated offense-relative field-position bin.
3. Keyed reconciliation fixtures pass.
4. Raw, venue-neutral, adjusted and ranked EPA/play and EPA/poss.
5. A post-close Preview rehearsal of an EPA candidate that changes no V5 prediction, grade, rating, result or unrelated measure.
6. A website migration with release-aware labels.
7. Production activation only on a separate owner approval, with a verified rollback target.

## Scope and constraints

**Out of scope.**
- Seasons other than 2021 (lab) and 2026 (serving).
- Postseason, which is not in the release universe. An absent postseason capture is expected.
- Predictive use of EPA.
- Changes to `byplay_v1`, `byplay_v2` enrichment, V5 lineage, ratings and forecasts.
- Pushes before the verified December 13 close and the owner's push instruction.

**Timing.**
- Increments 6–8: local code plus lab-root runs (create-once, receipts, R2 refusal, as in Increment 5).
- Increments 9–10: code may land before the close. Migration, lake writes, staging and activation happen only after the verified December 13 close.

**Stop gates (return to Sol).**
- The pilot's complete-possession figures do not reproduce.
- Any companion play maps to zero or several possessions.
- Field-position boundary or direction fixtures fail (splits are withheld).
- A reconciliation fixture's owner, category or contribution is wrong.
- 2026 R parity fails.
- An in-scope 2026 capture has all-null clocks without a recovery pin.
- An unexplained `byplay_v1`/`byplay_v2` identity difference in 2026.
- Any unexpected-field difference in the parity proof.
- The storage threshold is exceeded.
- The new reader fails to serve the active PPA release or the rollback target.

## Ordered changes

### Increment 6: possession EPA components (lab, 2021)

New `src/cks_picks_cfb/epa/aggregate.py`.

**Population and join**
- The game population is exactly the pilot regular-season receipt's game list (`epa-pilot-2021-regular-season-e85d3252d4b0`, 849 games). The new stage's identity binds to that receipt.
- Run `build_possession_ledger(byplay_v2_subset, population, play_identity="byplay_v2")`.
- Expand each possession's `source_play_ids` JSON list. Entries are `season:game_id:source_play_id` strings (`possession_measurements.py:96`, `:342`). Parse them into keys.
- Every one of the 144,296 companion rows must map to exactly one possession. Zero or duplicate mappings are a stop gate.

**Possession components**
- Eligibility is the companion's `epa_eligible` (`scrimmage_play_mask`, the basis of the pilot evidence and of the current descriptive stats). The ledger's `play_filters.eligible_play` decides nothing here.
- Per possession: `epa_sum`, `eligible_plays`, `valued_plays`, `missing_plays`, and `status ∈ {complete, incomplete, zero_eligible}`.
- Each play also carries an explicit `retained` flag (eligible and its possession complete) and a `contribution` (its EPA if retained, else 0).
- **Attribution and inclusion are separate.** The possession owner is the ledger possession's offense. Inclusion is the `retained` flag. A kick-return TD has a valid owner and non-null EPA, yet contributes 0 retained plays and 0 EPA.

**Team-game components**
- Offense rows sum retained contributions over the team's possessions. Defense rows mirror the opponent's offense over the same retained plays.
- Counts carried: eligible, valued and retained plays; complete, incomplete and zero-eligible possessions.
- Points per possession and scoring attribution are untouched: `build_measurements` outputs must be byte-identical (test).

**Field position (source of truth: Silver `plays.yards_to_goal` by provider play ID)**
- New `epa_field_position_bin`, computed from Silver `yards_to_goal`, joined on `(season, game_id, source_play_id)`. Never from enrichment output, which zero-fills missing values (`enrichment.py:335`).
- Bins, offense-relative:

  | `yards_to_goal` | Bin |
  |---|---|
  | 1–20 | opponent red zone (matches v2 `red_zone`, `yards_to_goal <= 20`, `enrichment.py:483`) |
  | 21–49 | opponent territory |
  | 50–79 | own territory (midfield, 50, counts as own territory) |
  | 80–99 | own deep |
  | 0, 100, <0, >100, non-integer | `invalid` |
  | null | `unknown` |

  `invalid` and `unknown` are reported separately and never imputed.
- v2 `field_position_bin` is left as is and recorded as a known issue.
- **Gating tests:**
  - boundary fixtures at 1, 20, 21, 49, 50, 79, 80 and 99, plus 0, 100, −1, 101, 50.5 and null
  - red-zone concordance with v2 `red_zone` on rows with valid Silver `yards_to_goal`
  - committed direction fixtures: real 2021 plays whose text names a yard line on the offense's own side and on the opponent's side, asserting the bin
- **Diagnostic only, not gated:** mean `ep_before` by bin, because down, distance and time also move EP.
- The pilot's coverage comparison is repeated by the new bin.

**Keyed reconciliation fixtures** (`tests/fixtures/epa/aggregation/`, real 2021 plays)
- Cases: pick-six, fumble-return TD, kick-return TD, punt-return TD, blocked kick, safety; own and opponent fumble recovery, interception without a score, turnover on downs, punt; an offensive TD whose play type contains "Fumble".
- Each fixture asserts: the possession owner (possession ID and offense), the ledger scoring category, `epa_eligible`, `retained`, and the exact contribution to the team-game retained play count and EPA sum.
- Plus offense/defense mirror sums, and categorized engine-versus-v2 flag differences.

**Lab stage** `epa-possession-2021-<sha12>` must reproduce the pilot exactly: 100 incomplete possessions, 105,148 retained plays, 1,698 team-games, 227 teams.

### Increment 7: team-game and team-season aggregation (lab, 2021)

**Metrics and denominators** (one definition each):

| Metric | Numerator | Denominator |
|---|---|---|
| `epa_per_play` | retained EPA sum | retained plays |
| `epa_per_possession` | retained EPA sum | retained complete possessions |
| `epa_pass`, `epa_rush`, `early_down_epa` | retained EPA sum of the subset | retained plays of the subset |

- Subsets use the `data/team_stats.py` `_role_rows` definitions (dropback; rush and not dropback; down 1–2), restricted to retained plays.
- A zero denominator gives null.

**Registry and contracts**
- Additive `cfbfastr_*` ids in `metrics/registry.py`, with source `byplay_epa_v1`. The PPA alias `epa_per_play` stays for frozen research and is unused by new datasets.
- New contract `team_game_epa_v1`. Existing hashes stay unchanged.

**Cumulative snapshots** pool numerators and denominators over `week < as_of_week`. Tests:
- appending future games leaves earlier snapshots byte-identical
- defense allowed equals the opposing offense on the same retained plays
- season pools equal the summed game components

Lab stage for 2021.

### Increment 8: opponent adjustment (lab, 2021)

- **One path:** a new `adjusted_epa_metric(rows, *, metric, season, active_week)` generalizes `build_team_adjusted_epa`. It builds `TeamGameValue` observations from the metric's numerator and denominator and calls `adjust_team_game_values` (`charts/adjusted_epa.py:132`) exactly once per window.
  - That function fits venue by WLS, then calls `adjust_possession_history` once.
  - Nothing calls `adjust_possession_history` directly for EPA.
- **Adjusted metrics:** `epa_per_play` (denominator: retained plays) and `epa_per_possession` (denominator: retained complete possessions). These are the two adjusted measures served today.
- **Raw only:** `epa_pass`, `epa_rush` and `early_down_epa`, as today.
- **Output columns** per (as_of_week ≥ 3, team, role, metric): raw, venue_correction, neutral, opponent_adjustment, adjusted, adjusted_rank, cohort_size, venue_coefficient, venue_identified, adjustment_method.
- **Tests:**
  - a spy proves exactly one `adjust_possession_history` call per (window, metric)
  - venue is applied to both metrics
  - defense allowed mirrors the opposing offense's retained plays
  - defense ranks lower-is-better and offense higher-is-better
  - the raw → adjusted decomposition closes to 1e-9
  - V5 `IntendedUpdate` inputs are digest-identical

Lab stage for 2021.

### Increment 9: serving contract, 2026 EPA candidate and Preview rehearsal

**Frozen serving contract**
- **New sets** in `contracts/projection_sets.json` (and its web copy):
  - chart set `charts_v3`
  - projection set `resume_v2` = `resume_v1` tables − `team_adjusted_epa` + `team_game_epa` + `team_epa_snapshots`, with `chart_set: charts_v3`
  - `staging_set` becomes `resume_v2`
  - `resume_v1` and earlier sets are unchanged
- **New tables** (live tables plus `season_release_*` copies, immutable trigger and grants, as in migrations 0026 and 0027):
  - `team_game_epa`, keyed `(season, game_id, team)`. Columns: week, opponent, site, and `off_`/`def_` × {retained_plays, epa_sum, pass_retained_plays, pass_epa_sum, rush_retained_plays, rush_epa_sum, early_retained_plays, early_epa_sum, eligible_plays, valued_plays, complete_possessions, incomplete_possessions, zero_eligible_possessions}.
  - `team_epa_snapshots`, keyed `(season, as_of_week, team, role, metric)` with metric ∈ {epa_per_play, epa_per_possession, epa_pass, epa_rush, early_down_epa}. Columns: numerator, denominator, raw, plus the Increment 8 adjustment columns (null for raw-only metrics and before week 3), and coverage counts (games, eligible_plays, retained_plays, complete, incomplete and zero-eligible possessions).
- **PPA rows not written under `resume_v2`:**
  - `team_season_stats` metrics `ppa_per_play`, `epa_pass`, `epa_rush`, `early_down_epa`
  - `team_game_measurements` `eligible_epa`, `epa_per_possession`
  - `team_possession_stats` `epa_per_play`, `epa_per_possession`
  - `team_possession_adjusted` `epa_per_possession`
  - `team_game_stats` `off_/def_epa_n/_sum`, written NULL
- **Migration 0030:** creates the two table pairs and drops NOT NULL on those four `team_game_stats` columns in the live and release tables. It adds no CHECK changes, because the EPA ids live only in the new tables.
- The matchup publication gate at `matchup_publish.py:596` switches its per-team game count from `epa_per_play` rows to `ppp` rows.
- **Set-aware validation:**
  - `release.py` `_require_staging_set` and the `PROJECTION_KEYS` loop (:442) iterate the recorded set's tables.
  - `PROJECTION_KEYS` gains the new keys.
  - The week-3 adjusted requirement (:529) is per set (`team_adjusted_epa` for older sets, `team_epa_snapshots` for `resume_v2`).
  - Under `resume_v2`, the PPA rows listed above must be absent and the `team_game_stats` EPA columns null.
  - Also updated: `REQUIRED_CHECK_SETS`, the `projection_charts` keys and columns, `contracts/schema.sql`/`schema.ts` and `web/src/lib/schema.ts`.

**Source mapping** (old PPA source → `resume_v2` source)

| Surface | Old PPA source | `resume_v2` source |
|---|---|---|
| Team profile headline "PPA/poss"; `UNIT_METRICS` `epa_per_possession` | `team_possession_stats` | `team_epa_snapshots` `epa_per_possession` raw |
| `UNIT_METRICS` `ppa_per_play`, `epa_pass`, `epa_rush`, `early_down_epa` (team page, matchup unit table, share card) | `team_season_stats` | matching `team_epa_snapshots` metric, raw |
| Efficiency graph | `team_game_stats` `epa_sum/epa_n` | `team_game_epa` `epa_sum/retained_plays` |
| Adjusted EPA/play tab | `team_adjusted_epa` | `team_epa_snapshots` `epa_per_play` adjusted |
| Possession graph, raw and adjusted | `team_possession_stats` / `team_possession_adjusted` `epa_per_possession` | `team_epa_snapshots` `epa_per_possession` |
| Game log EPA | `team_game_stats` / `team_game_measurements` | `team_game_epa` |
| Downs graph early-down | — | `team_game_epa` early columns; season values from `team_epa_snapshots` `early_down_epa` |
| PNG export slugs | `…-ppa-per-play`, `…-ppa-per-possession` (kept for PPA releases) | `…-epa-per-play`, `…-epa-per-possession` |

**2026 EPA candidate (after the verified close)**
- **R reference generator:**
  - Parameterize `scripts/research/epa/generate_cfbfastr_fixtures.R` (`SEASON <- 2021`, :91) with `--season`, defaulting to 2021.
  - Regenerating the committed 2021 fixtures and the 2021 week 5 lab reference must be byte-identical to the committed files and receipt SHAs.
  - Then generate a 2026 week 5 reference. Parity is hard, within 1e-5, under the pilot's rules.
- **New `scripts/pipeline/build_epa_candidate.py --season 2026 --base-manifest conf/season/2026/revision_manifest_w16_v1.json`:**
  - It requires the base manifest's SHA-256 to equal the active Production release's `revision_manifest_sha256` (the certified final close).
  - It reads the `plays`, `games` and `teams` Silver parents from that manifest's refs.
  - It builds `byplay_v2` (`play_identity="byplay_v2"`, `nullable_ppa`) and `byplay_epa_v1` for regular-season games through week 15. No postseason capture is expected. The clock-recovery check runs only on in-scope captures; an in-scope capture with all-null clocks is a stop gate.
  - v2-to-v1 identity is checked against the base manifest's `byplay`, as in the pilot.
  - It writes the two datasets to the Preview lake as content-addressed refs.
  - It writes a new `conf/season/2026/revision_manifest_w16_epa_v1.json` containing the base inputs verbatim, plus `byplay_v2` and `byplay_epa` refs, `derived_from {path, sha256}` and the code SHA.
  - The base manifest stays byte-unchanged (test).
  - The new filename must not match the `manifest_versions` `w16_v<N>` pattern (test).
- **Automation guard.** The final-close guard `final_released` in `scripts/ops/weekly_automation.py:707` recognizes only the committed `revision_manifest_w16_v*` file, so an active EPA release would make later scheduled runs re-run the final close.
  - `final_released` also accepts an active manifest whose `derived_from.sha256` equals the committed final manifest (unit test).
  - Owner action: set `CFB_WEEKLY_AUTOMATION_ENABLED=false` for the rehearsal window.
  - A `plan-only` dispatch after each activation must skip with "the final regular-season close (week 15) is already live".
- **Prepare and stage:**
  - `run_season.py prepare --revision-manifest <derived> --through-week 15 --as-of <base as_of>`, with no `--next-week`, writing to `artifacts/season/2026/epa-candidate`.
  - Then a manual Preview release following the runbook's [Preview sequence](../../ops/weekly_runbook.md#preview-sequence-stage-check-storage-then-activate): stage only (`release --stage-only`), check the storage gates, then activate. This does not go through the weekly automation, which skips after the close.

**Parity proof** (base: the certified final-close PPA release; candidate: the EPA release)
- **Expected to change**, and only these: `revision_manifest_sha256`, `run_id`, `rating_identity`, every `source_ref`, `release_id`, projection set name, `projection_checks`, `prediction_runs` row identity, `created_at`/`updated_at`.
- **Measurement identity, both sides** (amended; owner-approved 2026-12-10). `measurement_identity` hashes the revision manifest SHA, which differs for the derived manifest, so the two releases' identities are not equal. Instead:
  - the candidate's measurement outputs, identified under the **base** revision SHA, must equal the active release's `matchup_data_publications.measurement_manifest_sha256`;
  - the same outputs, identified under the **candidate** revision SHA, must equal the run manifest's `identities.measurement` and every candidate `matchup_data_publications.measurement_manifest_sha256`;
  - the candidate's `revision-manifest.json` bytes must hash to the run manifest's `identity.revision_manifest_sha256`, checked before any database connection.
- **Compared on stable keys** (exact for text and integers, 1e-9 for floats):
  - predictions and prediction_grades: `(game_id, target)`
  - `v5_rating_snapshots`: `(team, as_of_week)`
  - `team_rating_components`: `(team, as_of_week, component)`
  - games, venues, results and markets by their natural keys
  - `team_season_stats` and `team_possession_*` by `(season, as_of_week, team, role, metric|measurement_id)`, for non-PPA ids
  - `team_game_measurements` `ppp`
  - `team_game_stats` non-EPA columns, `team_game_yardage` and `team_resume` by their keys
- **Expected absent** in the candidate: the PPA rows listed above.
- **Expected new:** `team_game_epa` and `team_epa_snapshots`.

**Storage** (measured at rehearsal time on each branch; the December 7 figures are not reused)
- Logical size is Neon's branch measurement; `pg_database_size` is a diagnostic only. Measure the Preview branch before the first staging attempt and again after staging; the delta is always against that first baseline, including on retries. Production = its measured current logical size + the Preview delta.
- **Gates:** candidate release footprint ≤ final-close footprint + 10%; each branch's projected logical size strictly < 70% of the 1024 MB cap.
- A missing measurement pauses activation; the PPA release stays active.
- Both gates are applied between staging and activation, using the measurements and queries in the [Preview sequence](../../ops/weekly_runbook.md#preview-sequence-stage-check-storage-then-activate).

**Preview verification**
- The active Preview release ID equals the candidate's.
- The recorded projection set is `resume_v2`.
- Coverage counts read back from `season_release_team_game_epa` and `team_epa_snapshots` equal the candidate payload.
- `/api/health` reports week 15.

### Increment 10: website migration and deployment order

- **Reader:**
  - `metricSource(chartSet)` gives `"cfbfastr"` for `charts_v3`, otherwise `"ppa"`. It follows `explosivenessAvailable`.
  - `UNIT_METRICS`, the chart-config labels, the queries and the export slugs become functions of it, implementing the source mapping above.
  - Labels: "EPA/play" and "EPA/poss" for cfbfastr; "PPA" otherwise.
  - Coverage counts appear in the sample-size wording.
  - Field-position splits are published only if the Increment 6 gating tests passed.
  - A new methodology section covers the model, its 2004–2025 window, complete possessions and the relationship to PPA.
- **Tests:** fixtures for both sources (`?fixture=` switch); PPA-string specs per source; `make web-e2e`.
- **Deployment order** (each step verified before the next):
  1. Migration 0030 on Preview.
  2. Deploy the new reader to Preview while the PPA final-close release is still active. It must serve that release correctly, with PPA labels, verified by real Preview queries and browser checks.
  3. Stage the EPA candidate on Preview, pass the storage gates, then activate it, following the [Preview sequence](../../ops/weekly_runbook.md#preview-sequence-stage-check-storage-then-activate). Run the Increment 9 Preview verification and check EPA labels.
  4. Rollback evidence (amended; owner-approved 2026-12-10, because the tooling does not support a Preview rollback). All three are required:
     - (a) the new reader serves the active PPA release before the EPA release, met at step 5: confirm Production serves its active PPA release with the new reader (amended; owner-approved 2026-12-13);
     - (b) after activation, that same retained release is read by exact release ID and its PPA values and labels are checked;
     - (c) rollback is exercised on a disposable database.

     (a) is the browser check of the deployed reader on Production. (b) is `web/scripts/release-readback.ts`, which resolves, scopes and labels the retained release with the reader's own code but does not render pages, so it does not replace (a). Run it from `web/` with the Preview web reader role's URL; every query also runs in a read-only transaction. Take `pre.json` while the final-close release is still active (before step 3), `post.json` after activation, then compare:

     ```bash
     DATABASE_URL=<preview reader url> node --experimental-strip-types scripts/release-readback.ts read \
       --release-id <final-close id> --environment preview \
       --out ../artifacts/season/2026/epa-candidate/readback/pre.json
     DATABASE_URL=<preview reader url> node --experimental-strip-types scripts/release-readback.ts read \
       --release-id <final-close id> --environment preview \
       --out ../artifacts/season/2026/epa-candidate/readback/post.json
     node --experimental-strip-types scripts/release-readback.ts compare \
       ../artifacts/season/2026/epa-candidate/readback/pre.json \
       ../artifacts/season/2026/epa-candidate/readback/post.json \
       --successor <epa candidate id>
     ```

     `compare` exits 0 only if both files are Preview 2026 week 15 PPA evidence with nonempty PPA values in `team_game_stats`, `team_season_stats` and `team_adjusted_epa` and a non-null `epa_per_possession` value in `team_possession_stats`, the release went from `active` to `superseded`, the EPA candidate is now active, and labels, row counts, non-null counts (per column and per metric), hashes and samples are unchanged. Exit 1 is a failed comparison; exit 2 is bad input or an operational error. `read` never overwrites an existing file.
  5. Production, only on separate owner approval: migration 0030; the `dev` → `main` web release; confirm Production serves the active PPA release with the new reader; release the EPA candidate (`_preview_proof`); verify release ID, set, coverage and labels; confirm the rollback target stays retained; run a `plan-only` dispatch to confirm the skip.

## Increment 6 results

Completed 2026-12-09 with no stop gate.

- **Stage:** `epa-possession-2021-2337324d6b32` (`epa-possession.json` SHA-256 `4c3430d2a2b9c5dd32df87e52f496081b8e7f18e4fa75e91868226b33d6f4aa0`), `passed: true`. Predecessor: `epa-pilot-2021-regular-season-e85d3252d4b0` (receipt SHA-256 `735e28feb0c04a705ec4244688343a6302a6eaf2dce820cafec79202255d327e`). A rerun returned the same identity with byte-identical children. Code: `scripts/research/cfbfastr_epa_possession.py`, `src/cks_picks_cfb/epa/aggregate.py`.
- **Reproduction of the pilot, through `build_possession_ledger`:** 100 incomplete possessions, 18,943 complete, 10,189 with no eligible play, 105,148 retained plays, 1,698 offense team-games and 227 teams. Each matches the pilot's own recount and the pilot receipt's report.
- **Validation:** every one of the 144,296 companion plays maps to exactly one possession, and the companion, `byplay_v2` and ledger play-key sets are unique and equal. Offense and defense mirror sums are equal (retained plays 105,148, EPA sum 7,504.164). Red-zone concordance: 0 disagreements on 144,096 valid rows; 200 `invalid` rows (`yards_to_goal` 0 or 100) are reported separately and not compared. No `unknown` rows.
- **Fixtures:** six complete 2021 games cover all twelve contract cases, plus eight direction plays, with expected values derived from each rule and the play text. No fixture was edited to match module output. Engine-versus-v2 flag differences are recorded in `tests/fixtures/epa/aggregation/engine_v2_flag_differences.json`.
- **`build_measurements` regression:** digests of all four frames and the canonical `final_reconciliation` equal a baseline captured from commit `825ff70f`.
- **Evidence:** [`report.md` and `report.json`](cfbfastr-epa-adoption-evidence/possession/), byte-identical to the stage children.

Deviations:

- The final-score cap is inactive: the lab population carries no outcomes, as in the pilot, and no pinned 2021 finals source exists in the lab mirror (`final_score_cap_exercised: false`). The regression test likewise does not exercise the cap.
- The ledger classifies any play type containing "fumble" as non-offense, so the fixture offensive touchdown on a "Fumble Recovery (Own)" play expects `regulation_non_offense`. This pins existing ledger behaviour.
- A failed hard check raises and publishes nothing, instead of publishing `passed: false` as the pilot does.
- The field-position bin is Silver-derived because v2 `field_position_bin` is unusable ([known issue 20](../../data/known_issues.md#20-v2-field_position_bin-is-unknown-on-every-eligible-play-opened-2026-12-09)). Concordance passed, so field-position splits are not withheld.

Next gate: Increment 7.

## Increment 7 results

Completed 2026-12-09 with no stop gate.

- **Stage:** `epa-team-2021-55f6aebb8c57` (`epa-team.json` SHA-256 `f91c714795b8bb9e5d6d1ba95c3432ebdf45c392fc9a9126fa269430f089f541`), `passed: true`. Predecessor: `epa-possession-2021-2337324d6b32`, receipt SHA-256 `4c3430d2a2b9c5dd32df87e52f496081b8e7f18e4fa75e91868226b33d6f4aa0`, checked against the committed value before any write. A rerun returned the same identity with byte-identical children. Code: `scripts/research/cfbfastr_epa_team.py`, `src/cks_picks_cfb/epa/team_metrics.py`.
- **Outputs:** 16,980 team-game metric rows (1,698 team-games, two roles, five metrics) and 32,500 season-snapshot rows for as-of weeks 2 to 16, where the last snapshot is the full season.
- **Hard checks, all passed:**
  - Per-team-game keys, retained plays, retained EPA sum (tolerance 1e-9), complete possessions and coverage counts equal Increment 6.
  - Offense season totals are 105,148 retained plays, 18,943 complete possessions, 1,698 team-games and 227 teams.
  - The offense/defense mirror holds for every metric.
  - Season pools equal summed game components, and the last snapshot equals the all-games pool.
  - Every row passes `team_game_epa_problems`.
- **Null denominators** (team-games with no retained plays in the subset): 2 for `cfbfastr_epa_pass`, 1 for `cfbfastr_epa_rush`, 0 for the others.
- **Registry and contract:** `cfbfastr_registry_checksum()` is `4079128c8da5f9119bd35f8429ebc9f1b942c077cbb6deb84648d754d7744830`, source `byplay_epa_v1`, and `team_game_epa_v1` SHA-256 is `c2ddf0c371da5954e8b335498b9f1b1fa021220e01c9325b1377dffb24e6f9f8`; both are recorded in the receipt. `registry_checksum()` stays `b14cd9ad64dd702b52fc5d4f2a4219ee374624d9651ae4f7f2c5a457b6dca251` and is pinned by a test. Mapping to the names reserved for serving: `cfbfastr_epa_per_play` to `epa_per_play`, `cfbfastr_epa_per_possession` to `epa_per_possession`, `cfbfastr_epa_pass` to `epa_pass`, `cfbfastr_epa_rush` to `epa_rush`, `cfbfastr_early_down_epa` to `early_down_epa` (`CFBFASTR_SERVING_NAMES`).
- **Evidence:** [`report.md` and `report.json`](cfbfastr-epa-adoption-evidence/team/), byte-identical to the stage children.

Deviations:

- "Existing hashes stay unchanged" is read as: the new metrics live in a separate tuple `CFBFASTR_METRICS`, not in `METRICS`, so `registry_checksum()` and every manifest bound to it stay frozen. The legacy PPA alias `epa_per_play` is rejected by the new validator.
- `DatasetSchema` declares only integer, boolean and timestamp columns, so the float columns (`numerator`, `denominator`, `value`) are checked by the validator, not by the schema. The dataset key is `team_game_epa`, version `team_game_epa_v1`.
- The stage identity hashes the code SHA; the registry checksum and schema SHA are recorded in the receipt metadata, not hashed separately.
- Leaders and trailers include one-game teams (for example FCS opponents); the report is descriptive and applies no minimum-games filter.

Next gate: Increment 8.

## Increment 8 results

Completed 2026-12-09 with no stop gate.

- **Stage:** `epa-adjusted-2021-dcad36ba5be4` (`epa-adjusted.json` SHA-256 `353c36b6f7f50e929d791ac59e1342de4ec375d53edb6d06ea55d1abd3d4951a`), `passed: true`. Predecessor `epa-team-2021-55f6aebb8c57`, receipt SHA-256 `f91c714795b8bb9e5d6d1ba95c3432ebdf45c392fc9a9126fa269430f089f541`, checked against the committed value before any write. A rerun returned the same identity with byte-identical children. Code: `scripts/research/cfbfastr_epa_adjusted.py`, `adjusted_epa_metric` in `src/cks_picks_cfb/charts/adjusted_epa.py`.
- **Pins verified by SHA-256 before use:** classification `game_population.parquet` (`6ec3c3ec…`), neutral-site stage `simple-benchmarks-neutral-site-773ee2b62d74694a` (`0c926e5f…`), teams `teams_2021.json` (`c7a9c031…`), schedule `feature_frame.parquet` (`7cdfcfeb…`) and the postseason game-ID file (`99f1c2a7…`).
- **Population:** 849 games joined on `(season, week, game_id)`; 732 included (FBS vs FBS) and 117 excluded (all `fbs_fcs`). Neutral status was `neutral` or `non_neutral` for every game. Home/away identity from classification IDs matched the schedule's ordered names for every game.
- **Outputs:** 18,200 snapshot rows for as-of weeks 3 to 16, all five metrics. EPA/play and EPA/poss are venue-neutralized and opponent-adjusted through one call of `adjust_team_game_values` per window and metric; pass, rush and early-down stay raw with null adjustment columns.
- **Cohort size:** 130 teams for every as-of week, role and adjusted metric.
- **Venue coefficient:** unidentified (0) at as-of week 3, identified from week 4 on for both metrics; the correction is zero while unidentified and opponent adjustment still runs.
- **Hard checks, all passed:** pins, key sets, neutral status, ordered identity, 732/117 counts, roster membership, raw equals a direct pool of Increment 7 components (1e-9), offense/defense mirror, venue signs, decomposition closure (1e-9) and ranks.
- **Isolation:** tests show rating-state hashes of the V5 intended update are unchanged by adding or perturbing the new metrics, and the rating path imports neither `charts.adjusted_epa` nor the stage.
- **Evidence:** [`report.md` and `report.json`](cfbfastr-epa-adoption-evidence/adjusted/), byte-identical to the stage children.

Deviations:

- The neutral-site table has no `week` column, so it joins on `(season, game_id)`; the `(season, week, game_id)` equality is enforced across classification, schedule and Increment 7.
- The postseason game-ID file is an additional pin, because that is how the regular-season schedule is derived.
- The raw-equals-direct-pool check is non-trivial only for the two adjusted metrics; the raw-only metrics are built from the same pool.
- Army–Navy 2021 (401301056) is flagged non-neutral by the provider and kept as recorded.

Next gate: Increment 9.

## Increment 9 pre-close implementation

Local code landed 2026-12-10 on branch `connorkitchings/epa-increment9-serving`. Nothing is pushed; no migration, lake write, staging or activation has run. Increment 9 is not complete: the 2026 candidate and the Preview rehearsal wait for the verified close.

- **Landed:** migration `0030_team_epa_serving.sql` and schema copies; `charts_v3` and `resume_v2`; set-aware validation with a `team_epa_reconciliation` check; the `ppp` matchup gate; `build_epa_candidate.py`; EPA input loading in `prepare`; `check_epa_parity.py`; the automation guard; the Increment 10 reader.
- **Held:** `staging_set` stays `resume_v1` until the close is verified, because the weekly controller stages whatever it names.
- **Verified:** `make check`, `git diff --check` and `mkdocs build --strict` pass. Web lint, typecheck and unit tests pass.
- **Not verified:** anything against real 2026 data, R2 or Neon.

Deviations:

- The revision manifest has no `plays` ref; the builder resolves it from the base `byplay` version's sealed parents.
- `derived_from.path` is matched by filename.
- After the `staging_set` flip, a manifest without EPA inputs cannot be prepared. A late correction re-close needs its own derived EPA manifest, or the flip reverted.

Amendments (owner-approved 2026-12-10): the two-sided measurement identity rule in the parity proof, and the three-part rollback evidence in Increment 10 step 4. Production still needs separate owner approval and a verified rollback target. The readback harness for 4(b) is built and tested on a disposable database (see step 4); its live Preview run is post-close rehearsal work and has not happened. On the disposable database, all four PPA tables (`team_game_stats`, `team_season_stats`, `team_possession_stats` and `team_adjusted_epa`) read back from a week-3 PPA release staged through the real gates, and pass the final-close expectation with only the week changed. The same release without `epa_per_possession` fails it.

Mechanical amendment (2026-12-10): `run_season.py release --stage-only` (`make season-release STAGE_ONLY=1`, Preview only) stages and commits a candidate without activating it, so the storage gates can be applied before activation. The gates themselves are unchanged.

### Pre-close validation (2026-12-10)

Status: **Increment 9 pre-close implementation validated.** Increment 9 stays open for the certified final-close manifest, 2026 parity, the storage checks and the live Preview rehearsal.

`make check` passes (3324 Python tests passed, 17 skipped, plus the web checks).

`make web-e2e`: 558 passed, 10 skipped. The first run had one failure, a false positive: the matchup spec's "no PPA" assertion matched Appalachian State's abbreviation running into its name (`APPAppalachian`). The assertion now matches `PPA` only when no lowercase letter follows.

| Browser cases | Spec files (passed) | Passed |
|---|---|---|
| EPA | `charts-epa` (6), `model` expected-points methodology (1) | 7 |
| Retained PPA, charts | `charts` (33), `charts-situational` (24), `charts-gamelog` (8), `charts-possession` (7), `charts-bars` (5), `charts-capability` (2), `charts-export-theme` (2), `charts-navigation` (1), `charts-epa` PPA case (1) | 83 |
| Retained PPA, team pages | `teams` (28), `teams-hub` (9) | 37 |
| Retained PPA, matchup pages | `matchup` (25), `matchup-ratings-breakdown` (8), `matchup-tape` (6), `matchup-export-theme` (3), `matchup-rank-colors` (2) | 44 |
| Retained PPA, export | `share-export` (20) | 20 |

Pinned-R regeneration (R 4.6.2, cfbfastR 3.1.0, offline, in scratch copies): **CSV parity passed; session metadata differs only by generation time.**

| Output | SHA-256 | CSV data | Session provenance |
|---|---|---|---|
| `ep_model_layer.csv` | `b6453695…55b5d6` | match | — |
| `epa_sequences_expected.csv` | `f82ee0ac…cf4f1b` | match | — |
| `epa_clock_recovered_expected.csv` | `2aa66f86…0520b` | match | — |
| `--season 2021 --week 5` `epa_sequences_expected.csv` (10,415 rows) | `565c5536…519dd9` | match | — |
| `session_info.txt` (default and week 5) | — | — | only `generated_utc` differs |

The 2026 week 5 reference and its parity check still wait for the verified close.

## Increment 9 Preview rehearsal results

Run 2026-12-13. **The listed Preview verification passed. One display gap was found and since fixed; the fumble coverage gap is returned to planning and blocks Production (both below).** Production was not touched.

- **Candidate:** `preview-season-2026-0b05a41b44b750330074c196` (`resume_v2`), prepared from commit `00abec1f`, active on Preview. The final-close PPA release `preview-season-2026-82cd9df485bdbb2333cfff20` is retained and read back unchanged after activation (`release-readback.ts compare` exit 0).
- **Parity:** 2026 week 5 against cfbfastR, 9,228 rows, maximum EPA difference 1.8e-15. Against the PPA release, `check_epa_parity.py` passed with no failures.
- **Release readback:** all 24 `season_release_*` tables hash equal to the candidate payload, including `team_game_epa` (1,548 rows) and `team_epa_snapshots` (19,030 rows).
- **Health:** the reader, run locally against the Preview database, reports Week 15 on the EPA release, 1 of 1 predicted and lined.
- **Browser (same local reader):** Texas team page shows EPA/possession; a Week 14 matchup shows EPA labels and values where Production shows PPA; the Adjusted EPA/play and Possession efficiency graphs render, the latter with an EPA toggle; the method page has the expected-points section. The Week 15 matchup page shows neither label on either release.
- **Automation:** `plan-only` run `49127455086` skipped with "the final regular-season close (week 15) is already live".
- **Rollback evidence (c):** `test_owner_rollback_between_resume_v1_and_resume_v2` passed in both orders on a disposable database (2 passed, none skipped).
- **Storage (Neon logical size):** Preview 483.4 MB before staging, 572.5 MB with the candidate (+89.1 MB). Production 548.4 MB, projected 637.5 MB. Limit 716.8 MB. `pg_database_size`: Preview 549.6 MB, Production 525.4 MB.
- **Row footprint:** 60,261,878 bytes against 74,756,296 for the PPA release (0.81, limit 1.10).

**Display gap: Army and Navy show no EPA/possession.** Their team pages ask for the window through week 15 (`as_of_week` 16). The PPA release took that number from `team_possession_stats`, which reaches 16. `team_epa_snapshots` stops at 15, the same window as `team_season_stats`, so the offense and defense values and ranks show `—`. Success rate and the other `team_season_stats` rows are blank for these two teams on the PPA release as well. All EPA season figures exclude the week 15 game.

**Display gap fixed (web only, 2026-12-13).** The team page now falls back a week for season stats and possession stats separately (`fe30e09d`). On the local reader against Preview, Army and Navy show EPA/possession with ranks and a success rate from the through-week-14 window; points per possession keeps the week 16 window. Texas is unchanged.

**Fumble coverage.** 123 eligible 2026 plays that the provider labels `Fumble` get no EPA (R does the same; 2021 had none). Their possessions are dropped whole: 0.96% incomplete against 0.52% in 2021, mostly drives that went badly.

**Fumble coverage returned to planning (owner decision 2026-12-13).** Production (Increment 10 step 5) is blocked until a planning session decides the policy and any change is re-rehearsed on Preview.

The planning analysis later that day found that the label is mostly not lost fumbles. Dropped drives with a real fumble were somewhat below average, and those dropped for a mislabeled row were well above it; see [Fumble coverage policy](#fumble-coverage-policy).

Deviations:

- Migration `0029` had a comment-only edit after it was applied, which blocked every newer migration on both databases. The applied bytes were restored (`00abec1f`). Migration `0030` is on Preview only.
- The 2026 input mode and parity test for the R reference were missing and were added (`f105c687`).
- The test suite was updated for `resume_v2` (`785c7d64`), with a key-order-only change in `release.py`.
- The live `team_game_epa` and `team_epa_snapshots` tables were expected to match the candidate. They hold 0 rows by design: nothing writes or reads them, and only the owner and migrator logins have access.
- The new reader was checked by running it locally against the Preview database, not as a Vercel deployment, which needs a push. Rollback evidence (a) is therefore not met as written.

## Fumble coverage policy

**Approved by the owner 2026-12-13. Implemented (`e341bfde`) and passed the [Preview re-rehearsal](#fumble-rule-re-rehearsal-results); Production still needs its own approval.** All numbers come from `scripts/analysis/epa_fumble_coverage.py` ([report](cfbfastr-epa-adoption-evidence/fumble/report.md), [full numbers](cfbfastr-epa-adoption-evidence/fumble/report.json)), which stops unless it first reproduces the pinned `byplay_epa` and the served snapshot values of the Preview candidate.

### What the rows are

The provider's `Fumble` type appears in 2025 (76 plays) and 2026, and in no season from 2015 to 2024 held in the lake. Seasons before 2015 were not checked. 2026 has 136 such rows, 132 of them flagged eligible, in 119 games across 78 offenses (most: Arizona, 5), spread over Weeks 1–14.

| Play the row's text describes | Rows |
|---|---:|
| Run | 88 |
| Completed pass | 33 |
| Kickoff return | 6 |
| Stub or failed kick attempt (no play) | 4 |
| Interception return | 3 |
| Sack | 1 |
| Incomplete pass | 1 |

- 93 rows mention a fumble and 43 do not. 85 say "out of bounds"; 2 mention a recovery. Lost fumbles mostly arrive under `Fumble Recovery (Opponent)`, not under this label.
- The same offense takes the next snap on 121 rows.
- They are unscored because `Fumble` is in none of the engine's play-type lists, so the after-state down is null (`missing_input:down`, or `not_a_play` on down-0 rows). R does the same.
- All have `dropback = 0`, `rush_attempt = 0` and a null `success` in `byplay_v2`.

### Candidate rules

| Rule | What it does | Incomplete possessions | Restored possessions, mean EPA |
|---|---|---:|---:|
| Current (keep the drop) | Publish coverage counts only | 163 (0.96%) | — |
| Next snap | Relabel as own or opponent fumble recovery from who runs the next play | 44 (0.26%) | 0.16 |
| **Text type (recommended)** | Retype from the play text; the engine's own rules then find lost fumbles | 37 (0.22%) | 0.25 |
| Zero EPA | Keep the possession, give the play 0 | 37 (0.22%) | 0.53 |

Possessions already retained average 0.20 EPA. 2021 had 0.52% incomplete.

- **The restored drives are two different groups** (text type rule). The 79 whose row mentions a fumble average −0.05 EPA, 63% of them negative. The 41 restored from rows with no fumble in the text average +0.85. Together they average +0.25, against +0.20 for drives already retained, so the drop moves individual teams more than the league level.
- **Fumbles carry negative EPA when the ball is lost.** The 593 scored lost-fumble plays (`Fumble Recovery (Opponent)` and `Fumble Return Touchdown`) average −4.27 and 97% are negative; possessions holding one average −3.57. These rows are not part of the coverage gap. A kept fumble follows the result: the 81 scored `Fumble` rows that mention one average −0.65 (75% negative), and the positive ones are mostly gains. No sign is forced.
- **Effect of any fix:** about two thirds of 138 teams change adjusted rank by at least one place; the largest moves are 9 to 13 places. Mean value changes are about 0.003 EPA/play and 0.018 EPA/possession. The largest single changes are 0.02 EPA/play and 0.11 EPA/possession.
- **Next snap is wrong on 11 rows**, against the text rule: it scores 6 kickoffs and 4 non-plays as scrimmage plays, and values one run differently (gaps up to 4.9 EPA).
- **Zero EPA** inflates the restored drives by removing a play that averaged −0.32.
- **Success rate is the same under every rule.** It comes from `byplay_v2`, which no rule changes, and these rows are already left out of it.

### Approved rule

Apply only to rows whose Silver `play_type` is `Fumble`, and only inside the EPA path. `byplay_v2`, the possession ledger, ratings, forecasts, PPA and the label itself are unchanged.

1. First match on the play text, case-insensitive: `kickoff` → `Kickoff`; `kick attempt` → no play; `pass intercepted` → `Pass Interception Return`; `sacked` → `Sack`; `pass incomplete` → `Pass Incompletion`; `pass complete` or `pass to … for` → `Pass Reception`; the word `rush` → `Rush`; anything else → no play.
2. A retyped row goes through the engine unchanged, including its existing rules for opponent recovery and turnover on downs. `epa_eligible` follows `scrimmage_play_mask` on the new type, so kickoffs become ineligible.
3. A no-play row leaves the engine sequence, keeps its companion row, and gets `epa_missing_reason = not_a_play` and `epa_eligible = False`.
4. Every `Fumble` row matches a text pattern or is a no-play row; the builder prints both counts.

**Known limits:**

- Retyped plays count in EPA/play, EPA/possession and early-down EPA, but not in pass or rush EPA, whose flags come from `byplay_v2`.
- A lost fumble can score positive when the provider orders it after a later drive, because the after-state is then read from the wrong play. One 2026 case is material: UTSA at Florida Atlantic (game `401862817`) scores +4.59. R orders plays the same way, and the other positive scrimmage lost fumbles are small and at the end of a half. Recorded, not patched.

**Parity exception against R:** on raw provider types R leaves these rows unscored, so the engine now differs from R there. R given the same retyped input must match within 1e-5. Under the rule, only 2 other 2026 plays change, by at most 0.008 EPA. Seasons without the label (the 2021 lab stages and committed fixtures) must stay byte-identical.

### Tests

A fixture for each case, using real 2025 or 2026 rows where one exists:

- run fumbled out of bounds, possession kept
- completed pass fumbled out of bounds
- fourth-down fumble, turnover on downs
- run with no fumble in the text
- short `pass to … for` text form
- sack, and incomplete pass
- interception return fumbled
- kickoff return fumbled (ineligible)
- failed kick attempt, and bare stub row (no play)
- lost fumble recovered by the opponent: the engine relabels the retyped play (synthetic; no clear 2026 case)
- scrimmage lost fumble with the opponent taking over mid-half: EPA is negative

Also: the companion keeps every key; `byplay_v2` is byte-identical; a season without the label is unchanged.

### Re-rehearsal on Preview

1. Implement the rule in `epa/fields.py`, and apply the same retyping to the 2026 R reference input in `scripts/research/epa/prepare_cfbfastr_fixture_inputs.py`.
2. Let `build_epa_candidate.py` write `revision_manifest_w16_epa_v2.json`. It now always writes `_epa_v1`, which is create-once and pinned by the active Preview release.
3. Let `check_epa_parity.py` take the retained PPA release by ID. It now compares against the active release, which is the first EPA candidate.
4. Run `make check`, build the candidate, run the R parity (Week 5 holds 14 `Fumble` rows), prepare, and run the parity check.
5. Stage only, apply the storage gates, then activate with the first EPA candidate as the expected previous release. The gates are unchanged, with a new first baseline: both branches were pruned and compacted on 2026-12-13, so measure Preview again before the first staging, once Neon's `logical_size` (which lags) shows the prune. The 483.4 MB baseline from the first rehearsal no longer applies.
6. Rerun the Increment 9 Preview verification.
7. Read the retained PPA release into a new `post` file and compare it with the existing `pre.json`, with `--successor` set to the new candidate.

### Owner decisions (2026-12-13)

- **Rule:** the text type rule and the rest of this section, approved.
- **Storage:** the proposed gate amendment was not accepted. Instead both Neon branches were pruned to 3 releases and compacted the same day: Production 525.4 MB to 334.6 MB and Preview 549.6 MB to 355.9 MB (`pg_database_size`; `session_logs/2026-12-13/04-neon-prune-and-fumble-approval.md`). The gates stay as written.
- **Rollback evidence (a):** moved to Increment 10 step 5, as proposed. The PPA release is superseded on Preview and Preview cannot be rolled back with the current tooling.
- **Out of scope:** 38 down-0 rows under other types, mostly kickoff and punt-return fumble recoveries, are also flagged eligible and drop their possessions. They are most of the remaining 0.22%.

## Fumble rule re-rehearsal results

Run 2026-12-13. **Passed, with one stop condition that tripped as written and was accepted by the owner.** Production was not touched.

- **Candidate:** `preview-season-2026-85c47f754f2351405181a679`, built with manifest `revision_manifest_w16_epa_v2.json` (`fac3a691`), now active on Preview. It superseded the first EPA candidate `…0b05a41b44b750330074c196`.
- **Rule counts:** 136 `Fumble` rows: 132 retyped (88 `Rush`, 33 `Pass Reception`, 6 `Kickoff`, 3 `Pass Interception Return`, 1 `Sack`, 1 `Pass Incompletion`) and 4 no play.
- **Parity:** Week 5 against cfbfastR on the retyped input, 9,227 rows, maximum EPA difference 1.8e-15. `check_epa_parity.py` against the retained PPA release passed. All plays equal the approved analysis within 1e-12, and the 19,030 snapshot rows within 1e-9. Incomplete possessions 37 (0.22%).
- **Stop condition:** 2 non-`Fumble` plays changed, the larger by 0.00847 EPA, against a limit of 0.008. The 0.008 was the analysis value rounded to three places (unrounded 0.008470). The owner approved continuing before staging.
- **Storage (Neon logical size, MB = 1,048,576 bytes):** Preview 378.8 MB before staging, 456.6 MB staged (+77.7 MB). Production 357.6 MB, projected 435.3 MB. Limit 716.8 MB.
- **Row footprint:** 60,261,622 bytes against 74,756,296 for the PPA release (0.81, limit 1.10).
- **Activation:** the first attempt timed out on the database connection before activating anything; the Mac was sleeping on battery during the session. A rerun of the same command over the staged release succeeded (readback SHA-256 `256538df673c42e9f6d5b7103cd8abc4dc87a7e8f835c9a1fff5cfed79fb5d14`).
- **Release readback:** `team_game_epa` (1,548 rows) and `team_epa_snapshots` (19,030 rows) equal the candidate payload, with no missing or extra keys and no value differences above 1e-9.
- **Retained PPA release:** `release-readback.ts compare` against `pre.json` exited 0.
- **Health and browser (local reader on Preview):** Week 15 on the new release, 1 of 1 predicted and lined. Texas and Army team pages show EPA/possession; a Week 14 matchup shows EPA labels; the Adjusted EPA/play and Possession efficiency (EPA toggle) graphs render; the method page has the expected-points section.
- **Automation:** `plan-only` run `49180987306` skipped with "the final regular-season close (week 15) is already live".
- **Production:** `/api/health` still reports `production-season-2026-82cd9df485bdbb2333cfff20`, Week 15.

**Amendments:**

- The 0.008 EPA stop condition is read as the rounded figure; the exact value is 0.00847.
- The readback and local reader used the Preview pipeline login from `with_preview_env.sh`, not the web reader role that Increment 9 names. The web role holds `SELECT` on both EPA tables.
- The builder prints the rule counts from `fumble_rule_counts`; `build_byplay_epa` does not return them.

**Additional known limit:** a `Fumble` row whose text ends in a "NO PLAY" penalty is still typed by its action, because the approved patterns have no penalty case. One 2026 row does this: game `401862703`, play `401862703606`, scored as `Pass Reception`. The rule is unchanged.

## Closeout checks before Production

Run 2026-12-13 on local `dev` (`afcb26f8`), after the fumble rule re-rehearsal.

- `make check` passed (3,468 Python tests, 19 skipped, plus the web lint, typecheck, unit tests and build).
- `make web-e2e` passed (558 passed, 10 skipped). Its last run had predated the Army/Navy web fix `2d56e7e7`.
- A read-only query of `season_releases` on Preview shows the active `preview-season-2026-85c47f754f2351405181a679` holds the `resume_v2` tables, built from `fac3a691`.
- PR #40 is mergeable. Its failing web dependency audit is non-blocking and comes from development dependencies only (`npm audit --omit=dev`: 0 vulnerabilities).

CI then failed on PR #40: `test_epa_build_measurements_unchanged` hashed raw float sums captured on macOS. On x86 Linux the EPA sums differ by at most 3.6e-15, and the pre-EPA code and current code give identical digests there. The test now rounds to 9 decimals, with the baseline recaptured from the same pre-EPA commit `825ff70f` (`8c01e375`).

## Production activation results

Run 2026-12-13 on the owner's approval. **Passed.** Production serves the EPA release.

- **Migration 0030:** applied with the owner login; it was the only pending migration.
- **Web release:** PR #40 merged into `main` (`f736b41c`) and deployed.
- **Rollback evidence (a):** with `production-season-2026-82cd9df485bdbb2333cfff20` still active, the new reader served it with PPA labels in the browser. Page text before and after the deploy showed the same PPA values; the differences were the yards per play rows, the method page's expected-points section, and Army team unit stats that had shown dashes on the old reader.
- **Storage (Neon logical size):** Production 357.6 MB before release; projected 435.3 MB with the Preview delta of 77.7 MB. Limit 716.8 MB.
- **Release:** `production-season-2026-85c47f754f2351405181a679`, `resume_v2`, released from a detached worktree at `fac3a691` with the Preview proof. Readback SHA-256 `256538df673c42e9f6d5b7103cd8abc4dc87a7e8f835c9a1fff5cfed79fb5d14`, identical to Preview's.
- **Coverage:** `season_release_team_game_epa` 1,548 rows, `season_release_team_epa_snapshots` 19,030 rows, 17,020 complete and 37 incomplete offensive possessions.
- **Live site:** `/api/health` reports the new release at Week 15, 1 of 1 predicted and lined. Team, matchup and graph pages show EPA labels and no PPA; the Model and Ratings pages return 200.
- **Rollback target:** `82cd9df4`, `49d16064` and `98cfabfd` are retained. The owner can return to the PPA release with `make season-rollback` to `production-season-2026-82cd9df485bdbb2333cfff20`; this was not exercised on Production.
- **Automation:** `plan-only` run `49186030830` skipped with "the final regular-season close (week 15) is already live".


## Validation

- **Each increment:** its focused tests, `git diff --check`, `mkdocs --strict`, and `make check` before merging into local `dev`.
- **Increments 9 and 10:** additionally `make web-e2e`, the release gates, and the readbacks above.
- **Lab stages:** create-once, with rerun idempotence.

## Handoff and amendments

- Each increment runs in its own `implement-plan` session.
- The pilot's amendment rule applies: mechanical changes are recorded; material ones go back to Sol.
- Production database changes, releases and rollback need the owner's explicit go-ahead.
