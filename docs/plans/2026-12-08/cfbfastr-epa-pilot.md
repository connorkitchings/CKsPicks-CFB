# cfbfastR EPA adoption: pilot contract (EPA increments 1–5)

- **Status:** Implemented locally. Increments 1–5 are complete. The December 9 decision gate approved planning the descriptive adoption contract for Increments 6–10, now written as the [descriptive adoption contract](../2026-12-09/cfbfastr-epa-adoption.md).
- **Created:** 2026-12-08
- **Planner:** Sol
- **Approval source:** Owner, 2026-12-08, with corrections to the holdout year, provider identity and parity stages
- **Implementation log:** `session_logs/2026-12-08/02-v6-increment3-score-and-epa-pilot.md` and `session_logs/2026-12-08/03-epa-increment1-preview-completion.md` (Increment 1); `session_logs/2026-12-08/05-epa-increment2-model-adapter.md` (Increment 2); `session_logs/2026-12-08/06-epa-increment3-state.md` (Increment 3); `session_logs/2026-12-08/07-epa-increment3-recovery.md` (Increment 3 follow-up); `session_logs/2026-12-09/01-epa-increment4-fields.md` (Increment 4); `session_logs/2026-12-09/02-epa-increment5-pilot.md` (Increment 5) and `session_logs/2026-12-09/03-epa-pilot-decision.md` (decision gate)
- **Commit policy:** Separate plan commit before implementation; each increment commits on local `dev` as its tasks complete. Nothing is pushed until the verified December 13 final close and the owner's push instruction.

## Goal and acceptance

**Problem.** Every EPA-style measurement in the project is CFBD PPA. `epa_per_play` is an alias of `ppa_per_play` (`src/cks_picks_cfb/metrics/registry.py`). PPA comes from an expected-points model whose training window and inputs are undocumented. Its nulls are systematic by situation ([known issue 3](../../data/known_issues.md#3-zero-ppa-plays-that-may-be-missing-values)), and CFBD revises turnover values after the fact. The project has no independent per-play expected-points value whose model, inputs and version it controls.

**Outcome.** A pinned, offline Python implementation of the published cfbfastR expected-points model, with values carried next to PPA in a new versioned play dataset. Its parity with the R reference is proven on committed fixtures. A pilot through the 2021 regular season, written only to the local lab root, shows where the two measures agree and disagree, and why, and supplies the coverage evidence needed to choose a missing-data policy for aggregation.

**Destination.** Independent cfbfastR EPA becomes the standard descriptive measurement across Stratum CFB, whether or not it improves predictions. It replaces PPA in every newly published descriptive surface, including the 2026 website. Unchanged: original CFBD PPA (kept for lineage and diagnostics), historical releases and their labels, frozen research, V5 predictions and the official 2026 record. This contract delivers the first five increments of that program; the rest is outlined in [Adoption roadmap](#adoption-roadmap-increments-610-outline-only) and needs a second contract.

**Acceptance (all required):**
1. An input audit records the source and transformation of every model input, and coverage by season and play type. The source partitions are pinned.
2. The model file, upstream revision, R and cfbfastR versions and the licenses are pinned and verified, with checksums.
3. The Python adapter loads the pinned model with the installed xgboost, makes no network calls at runtime, and matches the committed R fixtures within 1e-5 on EP and EPA, with identical eligibility and missingness.
4. State normalization produces seconds left in the half, possession-relative state and pre-play score. Overtime and unresolvable states are quarantined with a reason, and no missing value is filled.
5. A new dataset contract `byplay_epa_v1` exists. Existing contracts are byte-unchanged.
6. Pilot reconciliation reports exist for the hand-picked games, one week and the 2021 regular season. In each, identity is preserved and PPA matches the pinned source exactly.
7. The owner approves a missing-data policy for aggregation and records a go or no-go decision at the [decision gate](#decision-gate). Only after a go is a contract written for increments 6–10.

## Baseline and constraints

**Baseline.** Increment 3 results commit `ae9c1edd` before merging into local `dev`, worktree `.worktrees/connorkitchings-v6-resume-epa`. Facts verified on December 8:
- **Clock.** Silver `plays` keeps `clock_minutes` and `clock_seconds` (`src/cks_picks_cfb/data/silver/builders.py:293`). The mirrored 2015–2019 and 2021 `byplay_v1` partitions lack both clock fields and `source_play_id`, and Silver `plays` is not pinned in the 6A rebuild's Silver summary (Increment 3 brief, unsupported measurements).
- **Zero fills.** `features/byplay/enrichment.py` keeps `ppa` nullable when `nullable_ppa` is set (the 6A build). It still fills these with zero: `yards_gained`, `yards_to_first`, `yards_to_goal`, `yard_line`, `offense_score`, `defense_score` and `down`; `season`, `week`, `game_id`, `quarter` and `play_number`; and the special-teams and play flags. A filled zero is indistinguishable from a real zero for an expected-points model. For example, `down == 0` and `yards_to_goal == 0` are not valid states.
- **Identity.** Play identity follows [known issue 15](../../data/known_issues.md#15-sequence-key-dedup-removes-distinct-provider-plays-confirmed-2026-10-09). `byplay_v2` is provider-keyed, and `byplay_v1` fails closed on a distinct-play collision. One 2021 collision game exists: `401310699`. Evidence: `docs/plans/2026-10-08/repair-track-evidence/play-identity-census.json`, `src/cks_picks_cfb/data/play_order.py`.
- **Running score.** The running score is not monotonic in the feed ([known issue 1](../../data/known_issues.md#1-play-by-play-running-score-is-not-monotonic-opened-2026-10-02)).
- **Period labels and order.** Period labels and play order can disagree with the clock ([known issue 17](../../data/known_issues.md#17-some-plays-carry-a-stale-period-label-and-play-order-disagrees-with-the-clock-opened-2026-10-09)).

**Pilot identity.** Use provider-keyed `byplay_v2` with exact string IDs. When a compatible pinned v2 partition is unavailable, rebuild it locally under `CFB_LAB_LOCAL_ROOT` from pinned Silver `plays` using `build_preaggregation_pipeline(play_identity="byplay_v2", nullable_ppa=True)` after the read-only audit. Keep the 6A v1 mirror read-only for historical comparisons. Never derive v2 from the lossy v1 rows.

**Owner decisions (December 8, 2026).**
1. **Look-ahead exposure.** cfbfastR's expected-points model is reported as fitted on 2004–2025. This window covers every development season (2015–2019 and 2021–2025), including 2022–2025 reserved for Increment 4 comparisons. This contract builds it as data infrastructure only. Any later predictive use must declare this exposure the way CFBD PPA's unknown window is declared. The registered 2026 holdout is outside the reported window.
2. **Parity reference.** Install a pinned R and cfbfastR only to generate committed fixture CSVs. The pipeline stays pure Python, and no R runs in CI or at runtime.
3. **Scope.** This contract covers increments 1–5 only. Pilot outputs go to the local lab root, with no R2 Silver writes. Increments 6–8 are aggregation and opponent adjustment; Increment 9 is the full 2026 pipeline with a Preview rehearsal, after the December 13 close; Increment 10 is the public website migration. All of them need a second contract, written after the decision gate.
4. **Claims to verify, not assume.** The following upstream claims are checked against upstream sources in Increment 2:
   - the model is "multiclass XGBoost, 2,219,607 plays, 2004–2025"
   - sportsdataverse-py ships the same model file
   - cfbfastR and sportsdataverse-py are MIT licensed
   - xgboost 3.1.1, already installed, loads the file
5. **Reuse existing evidence.** Build on the play-identity census, `play_order.py` and the nullable-PPA 6A Silver build. Do not re-derive them. The historical EPA database cleanup stays a separate backlog item.
6. **Increment 4 nominations stay on PPA.** Increment 3 nominations carry frozen CFBD PPA definitions. Moving any of them to cfbfastR EPA needs a dated amendment and a new ledger look.
7. **Priority (added by Amendment 1).** Descriptive EPA adoption is the primary initiative. V6 Increment 4 resumes after production verification of the public EPA migration, with offensive success rate still its nominated measurement. Any predictive use of cfbfastR EPA needs a separately approved research amendment.
8. **Separation from the holdout (added by Amendment 1).** Generating historical and 2026 descriptive EPA stays separate from predictive holdout evaluation. No 2026 forecast residual is inspected to choose an EPA methodology.

**Out of scope.**
- Production and Preview releases, Neon, R2 Silver writes, `contracts/`, weekly automation and pushes.
- Any change to `byplay_v1`, `byplay_v2`, `drives_*` or the V5 measurement lineage.
- Team aggregation and any forecast, rating or ledger look.

The exclusions on team aggregation and releases apply to this contract only. The second contract carries the adoption work in increments 6–10.

**Stop gates.** Stop and return to Sol if any of these occurs:
- A package license fails verification, local model use is unauthorized or fixture redistribution is prohibited. Verify model artifact rights separately from package licenses.
- xgboost 3.1.1 cannot load the published file without conversion.
- An auxiliary model, such as a field-goal model, is not loadable in Python.
- A model input has no pinned historical source.
- A retained v2 play lacks a unique Silver source match or the 2021 v2 rebuild changes the mapped play set outside game `401310699`. Account separately for intentionally filtered source rows.
- Parity fails after three diagnosed attempts. Per the debugging circuit breaker, name the shared assumption before trying a fourth.

## Ordered changes

### Increment 1: input readiness audit (read-only, writes no data)

- **Components.** Run `scripts/research/epa/input_audit.py` with focused tests in `tests/test_epa_input_audit.py`. Read-only: `features/byplay/enrichment.py`, `data/silver/builders.py`, `data/silver/contracts.py`, `data/play_order.py`, the 6A rebuild Silver summary and the Increment 3 Silver mirror. Output: `docs/plans/2026-12-08/cfbfastr-epa-evidence/input-audit.md` and `.json`.
- **Change.** Trace every model input to a source column and transformation: clock, period, down, distance, yards to goal, possession team, pre-play score for both teams, play order, and timeouts remaining if the model uses them (confirmed against the upstream feature list in Increment 2; recorded here as provisional). For each input, record:
  - whether it survives into Silver `byplay`, Silver `plays`, both or neither
  - every zero fill or default applied on the way, with the file and line
  - null rate and invalid-value rate (down outside 1–4, distance ≤ 0, yards to goal outside 1–99, clock outside 0–15:00), by season (2015–2019, 2021) and by play type
- **Source partitions.** Identify the Silver `plays` partition for each season and pin it by content SHA, read-only from the Preview lake. Check v2 rebuildability by identifying the source captures, play IDs and any correction inputs required for each partition. Measure clock matches from v2 to Silver plays on season, game ID and exact provider ID, including collision game `401310699`. Report absent pins or unavailable v2 rows as pending. The 2021 pins support both the pilot and the audit. Earlier seasons support audit coverage only.
- **Acceptance.** Every input has a source, every fill is listed, coverage tables exist, the partitions are pinned and the join is measured. Any input without a source triggers a stop gate.
- **Validation.** The audit writes nothing to any lake. `git diff --check`; `uv run mkdocs build --strict`.

### Increment 1 results

Increment 1 is complete as of December 8. The [local input audit](cfbfastr-epa-evidence/input-audit.md) ([JSON](cfbfastr-epa-evidence/input-audit.json)) traced every input through the six mirrored v1 partitions. The [Preview completion](cfbfastr-epa-evidence/preview-completion.md) ([JSON](cfbfastr-epa-evidence/preview-completion.json)) then pinned the sources read-only and settled the 2021 reconciliation, with no stop gate. Reproduce the audit with `CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6 uv run python -m scripts.research.epa.input_audit`. Reproduce the completion with `uv run python -m scripts.research.epa.preview_completion`, run from a clean commit; it needs only the five `CFB_R2_PREVIEW_*` variables and `CFB_LAB_LOCAL_ROOT`. Its evidence comes from commit `15c87ac9`.

- **Source pins.** Each season's Silver `plays` partition is parent 0 of its 6A `byplay` partition. All six (2015–2019, 2021) match the October census on URI, row count and SHA-256, and each uses `plays_v1` and was built from 16 captures. The 2021 pin is version `0a3314a3d48c77c0141077c5`, with 158,498 rows and content SHA `3a3d34bd…`. Create-once mirrors are at `source/silver-mirror/plays/<content_sha>.parquet` in the lab root.
- **Corrections lineage.** The shared last parent, `856e1bac8626b395e922464f`, is `data_corrections`: 65 rows, content SHA `1231e080…`. It is mirrored the same way.
- **Raw clock and state.** Before any fill, `clock_minutes` and `clock_seconds` are null on 4.33–4.85% of rows per season. Down, distance, yards to goal and both scores are never null in raw `plays`, so the down-zero rows in v1 are source values, not imputation. Overtime is recorded in `period` (244 plays in 2021). Clock values out of range appear only in 2021 (78 rows). Clock increases within a game and period are 0.04–0.07% of rows in 2015–2019 and 0.46% in 2021.
- **v1 reproduction.** A local rebuild of 2021 `byplay_v1`, with nullable PPA, the corrections parent and the collision exception for game `401310699`, equals the pinned v1 cell for cell: 150,827 rows, no differing cells and no dtype differences. The parquet bytes differ, but that is serialization only and not a gate.
- **v1 vs v2.** The local 2021 `byplay_v2` has 150,828 rows and passes the v2 contract. It is stored as lab stage `epa-byplay-v2-2021-dee7d8891103`. Outside game `401310699`, v1 and v2 agree on all 150,641 rows with no differing cells.
- **Collision.** At drive 5, play 6 of game `401310699`, v1 keeps provider play `-217` (a 6-yard pass reception) and drops `-218` (a 2-yard rush). This matches the census prediction. V2 keeps both, which accounts for its one extra row.
- **Clock join.** Joining v2 to `plays` on season, game ID and exact provider ID is one-to-one. All 150,828 v2 rows match, with no duplicate keys on either side. The 7,670 unmatched `plays` rows are timeouts, end-of-period markers, uncategorized events and placeholders. Among the 110,979 eligible regulation scrimmage plays (the default eligibility rule excludes overtime), the clock is missing on 5,009 (4.51%) and out of range on 26. Every missing clock is a postseason play lost to a capture-format defect, not a provider gap (Amendment 4).
- **Carried to Increment 3.** State normalization must handle the 4.5% of eligible plays with a missing clock, the 26 out-of-range clocks, clock increases within a period, down-zero source rows and overtime eligibility. Before modeling, it must also measure PPA missingness among eligible scrimmage plays; the v1 rate of 18.99% covers all rows.

### Increment 2: model pinning, Python adapter and R fixtures

- **Components.** New: `src/cks_picks_cfb/epa/__init__.py`, `src/cks_picks_cfb/epa/model.py`, `conf/research/epa/cfbfastr_ep_model.json` (pin), `scripts/research/epa/generate_cfbfastr_fixtures.R`, `tests/fixtures/epa/` (inputs, outputs and R session info) and `tests/test_epa_model.py`.
- **Pin.** In `conf/research/epa/cfbfastr_ep_model.json`, record:
  - the cfbfastR release tag and commit
  - the model file path upstream and its SHA-256
  - the auxiliary field-goal model, if one exists
  - the R version, the cfbfastR version and the versions of its model dependencies
  - the sportsdataverse-py file SHA-256, to confirm or refute that it is the same file
  - the license text hash for each project (owner reports MIT for both packages) and separate evidence for model artifact use and redistribution
  - the verified training-window and row-count claims, each with its upstream citation. A claim that cannot be verified is recorded as unverified.
- **Model file location.** Commit the model file under `src/cks_picks_cfb/epa/models/` only when the verified terms permit redistribution and the file is at most 10 MiB. Otherwise store it locally by SHA under the lab root and document an amendment for offline CI access before relying on it.
- **Adapter.** `model.py` loads the pinned file, refuses a checksum mismatch, builds the model's feature matrix from normalized state, and returns class probabilities and EP. It opens no network connection; a test asserts this by blocking sockets.
- **Fixtures, generated together in one pinned R session.**
  1. Model layer: a committed state grid of synthetic edge states plus sampled 2021 states, mapped to class probabilities and EP.
  2. EPA layer: full play sequences for at least three hand-picked games run through cfbfastR's own EPA path.

  Both layers are committed with `sessionInfo()` output. R is installed outside the repository, and installing it is confirmed with the owner when this increment starts.
- **Acceptance.** On the state grid, each class probability and EP must match the R reference within absolute tolerance 1e-5. Preserve the full sequence fixtures for Increment 3.
- **Validation.** `uv run pytest tests/test_epa_model.py -q`. Negative tests cover a checksum mismatch, a missing feature and a blocked network.

### Increment 2 results

Increment 2 is complete as of December 8, with no stop gate. The pin is `conf/research/epa/cfbfastr_ep_model.json`.

- **Pinned model.** The EP booster `ep_model.ubj` (SHA-256 `44516f56…`, 9,434,062 bytes, `multi:softprob`, 7 classes, 525 rounds) was trained on 2026-08-02 over 2004–2025 (2,219,971 rows). It is committed under `src/cks_picks_cfb/epa/models/` with its model card, an attribution notice and the sportsdataverse-py MIT text, and mirrored at `source/cfbfastr-models/<sha256>.ubj` in the lab root. It comes from sportsdataverse-py commit `05bfcb16`, which shipped it until 2026-12-01. The field-goal booster `fg_model.ubj` (SHA-256 `0da7e487…`, `yards_to_goal` plus four rule-era dummies cut at 2006/2013/2020) is pinned the same way.
- **Live booster not pinned.** The `cfb_model_artifacts` release and sportsdataverse-py HEAD serve a booster retrained on 2026-12-01 over 2004–2026 (SHA-256 `88fb8cee…`, 2,336,419 rows), in-sample on the 2026 holdout season. The owner chose the 2004–2025 booster to keep decision 1 true (Amendment 2). Release assets are replaced in place on retrain, so the pin cites git history, not the release.
- **Contract.** Features in order: `TimeSecsRem`, `yards_to_goal`, `distance`, `down_1`–`down_4`, `pos_score_diff_start`. Output class order `TD, Opp_TD, FG, Opp_FG, Safety, Opp_Safety, No_Score` with points `7, −7, 3, −3, 2, −2, 0`; EP is the probability-weighted sum. These were taken from the booster, the bundle manifest and the cfbfastR and sportsdataverse-py source.
- **Field-goal model in EPA.** cfbfastR's `epa_fg_probs()` replaces the pre-play probabilities of field-goal and extra-point attempts with a make/miss mixture: the make probability, plus the missed-kick state (opponent ball at 100 − (yards to goal + 8), first and 10, 5.07 seconds less, score difference negated) weighted by the miss probability. The booster loads in xgboost 3.1.1, so no stop gate. How the project treats it is a material choice reserved for Increment 3.
- **Rights.** cfbfastR and sportsdataverse-py are MIT (license hashes in the pin); the release repository `sportsdataverse-data` is CC-BY-4.0. The booster is a tracked, packaged file of the MIT sportsdataverse-py repository. Local use and redistribution with attribution are permitted.
- **Claims.** Verified: multiclass XGBoost; sportsdataverse-py ships the same file as the bundle; both packages MIT; xgboost 3.1.1 loads both boosters without conversion. For the pinned booster the vignette's 2,219,971 rows over 2004–2025 is verified. The owner's 2,219,607 is refuted for this booster: it appears only in the sportsdataverse-py ledger and changelog for the earlier June booster. Reproducing training is unverified: the training code is public but its training frame is not.
- **Adapter.** `src/cks_picks_cfb/epa/model.py` (`EPModel.load`, `predict`) reads the repository copy or falls back to `CFB_LAB_LOCAL_ROOT`, refuses a SHA-256 mismatch before parsing, checks feature names and class count, and refuses missing or non-finite inputs and downs outside 1–4 instead of filling them. It imports nothing that opens a socket; a test blocks sockets and still loads and scores.
- **R reference.** R 4.6.2 (Homebrew) with cfbfastR 3.1.0 built from commit `cd679d31` and R xgboost 3.2.1.1, in a user library under the lab root. Generation ran offline behind a dead proxy and never called the CFBD API. Rerunning it reproduces every CSV byte for byte.
- **Parity.** On 979 states (479 synthetic edge states, 500 seeded 2021 states) the maximum absolute difference is 1.1e-16 on class probabilities and 8.9e-16 on EP, against the 1e-5 tolerance.
- **Fixtures for Increment 3** (`tests/fixtures/epa/`): `ep_model_layer{_input,}.csv`, `epa_sequences_{input,expected}.csv` and `session_info.txt`, produced by `scripts/research/epa/prepare_cfbfastr_fixture_inputs.py` and `generate_cfbfastr_fixtures.R`. The sequences are three complete 2021 games run through cfbfastR's engine from play ordering through `.pbp_create_epa()`: collision game `401310699` (provider plays `-217` and `-218` are scored as consecutive plays), `401331241` and `401309648` (overtime, six turnovers). Every input row is kept; EPA is missing on 10 rows (overtime and end-of-period markers).
- **Carried to Increment 3.**
  - No 2021 game has only some clocks missing: all 38 null-clock games are null on every row. In that game cfbfastR still scores with a missing `TimeSecsRem` (xgboost's missing-value branch), and the adapter refuses such a state. The parity rule must state which missingness counts as identical.
  - The fixtures feed only `byplay_v2` rows. A CFBD response would also carry timeout and end-of-period rows, which cfbfastR's look-ahead logic reads.
  - Field-goal treatment needs a decision (see above).

### Increment 3: state normalization

- **Components.** New: `src/cks_picks_cfb/epa/state.py`, `tests/test_epa_state.py`.
- **Change.** From pinned `byplay` and the joined Silver `plays`, compute the state before and after each play:
  - seconds left in the half, from period and clock
  - possession-relative down, distance and yards to goal
  - pre-play score difference for the possession team
  - the next state, with possession changes and scoring events (touchdown, field goal, safety, turnover, turnover on downs, end of half) handled by explicit rules
- **Fills.** Inputs that the audit showed were zero-filled are re-read from a nullable source. A state with a missing input is missing, never zero.
- **Missingness (carried from Increment 1).** Measure PPA missingness among eligible scrimmage plays, not all rows, and record a reason for every missing or invalid EPA state.
- **Quarantine.** Overtime plays, plays whose order the audit flagged (`play_order.flag_unresolved_plays`) and transitions the rules cannot resolve are quarantined with an explicit reason.
- **Acceptance.** Synthetic tests cover every transition rule, the end of each half, a non-monotonic running score, a stale period label and a missing clock. A changed input affects only states that depend on it. Compare complete play sequences to the R fixtures from Increment 2. Require EPA within absolute tolerance 1e-5 and identical eligibility and missingness.
- **Validation.** `uv run pytest tests/test_epa_state.py -q`.

### Increment 3 results

Increment 3 is complete as of December 8, with no stop gate. State normalization is `src/cks_picks_cfb/epa/state.py` (`build_states`); sequence EPA is `src/cks_picks_cfb/epa/sequence.py` (`sequence_epa`), with `FGModel` added to `model.py` (Amendment 3). Both port cfbfastR `cd679d31`: `build_states` covers play ordering through `.pbp_prep_epa_df_after`, and `sequence_epa` covers `.pbp_create_epa` and `.pbp_epa_fg_probs`. The air-yards, player, pass-direction, participant, attribution and player-id stages are skipped; a grep of their files found no assignment to any column the ported stages read.

- **Committed three games** (`uv run pytest tests/test_epa_state.py tests/test_epa_sequence.py -q`). All 485 rows join one-to-one. Every state, flag and `play_type` column equals the R fixture exactly. The one exception is `new_TimeSecsRem`: R writes 0 on the 136 scored rows of the null-clock game `401331241`, Python leaves it null, and 134 of those rows carry the difference into `TimeSecsRem_end`. Composing `build_states` → `sequence_epa`, the class probabilities, `fg_make_prob`, `ep_before`, `ep_after` and EPA agree with R within 9e-16 on 337 scored rows. Null masks are identical apart from 138 documented divergence rows: 136 `missing_input:clock` and 2 `unresolved_order`. R's 10 NA-EPA rows are 4 `overtime` and 6 `not_a_play` (period markers).
- **2021 week 5** (local only; `CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6 uv run pytest tests/test_epa_sequence.py -k week5`). The R reference covers all 61 v2 games and 10,415 rows. It is written create-once to `output/epa-r-reference/2021-week5/` in the lab root by the `--week 5` mode of the fixture scripts, ran in 21 s, and has a `receipt.json` of pins and SHA-256s. Every state, flag and `play_type` column matches exactly. EPA agrees within 1.8e-15 on 10,262 rows, and null masks are identical on every compared column, with zero unexplained mismatches. No week-5 game is missing its clock. The 153 NA-EPA rows are 125 `not_a_play`, 16 `missing_input:play_text` (cfbfastR also nulls `play_type` and `down` when the text is missing) and 12 `overtime`.
- **Divergences from cfbfastR, all from contract rules.**
  1. Next-play clock filled with 0 (`R/pbp_prep_epa_df_after.R:198`): Python keeps it null unless no play follows in the half.
  2. Missing previous margin replaced by the post-play margin (`R/pbp_add_play_counts.R:270`): Python applies this only to a game's first row.
  3. Missing clocks scored through xgboost's missing-value branch: Python gives `missing_input:clock` (decision 2).
  4. Timeout EPA filled with 0 (`R/pbp_create_epa.R:295`): Python gives `not_a_play`. Timeouts are not fed (decision 3), so this never fires.
  5. Plays flagged by `flag_unresolved_plays` get `unresolved_order`; R scores them. This is collision plays `-217` and `-218`.
  6. Downs of 5 or more are refused instead of scored with an all-zero one-hot.
  7. Two row-level operations keyed on upstream game IDs are not ported, so that each input row keeps one output row: the row drop for game `302610012` and the play-ID swap for game `400852742`.
- **Field-goal wording.** The missed-kick state's probabilities are zero when its clock is 0 or less, so FG equals the make probability. Amendment 3 is worded to match `R/pbp_create_epa.R:459-464`.
- **Reference regeneration.** Rerunning both scripts in default mode reproduces the four committed CSVs byte for byte; only the `session_info.txt` timestamp moves.
- **PPA missingness among eligible scrimmage plays (carried from Increment 1).** Among the 110,979 eligible 2021 v2 scrimmage plays (`scrimmage_play_mask`; matches Increment 1), PPA is null on 270 (0.24%). Across all 150,828 v2 rows it is null on 20.67%.
- **Carried to Increment 4 and later.**
  - Missing-input rejection is tested only synthetically for a game with some clocks present and some missing, because no 2021 game has only part of its clocks missing.
  - The look-ahead branches for timeouts and period markers are ported but unexercised, because those rows are not fed.
  - The owner should confirm `unresolved_order` for the collision plays (R scores both).
  - Reasons emitted: `overtime`, `not_a_play`, `unresolved_order`, `missing_input:{clock,play_text,play_type,down,distance,yards_to_goal,yards_gained,offense,score,...}` and `unresolved_transition`, the last assigned only when EPA itself is null.

### Increment 3 follow-up results

The follow-up under Amendment 4 is complete as of December 8, with no stop gate. Of the 138 divergent rows, the 2 tied plays are now scored and match cfbfastR. The 136 null-clock rows are recovered in a separate committed fixture that matches cfbfastR on every row. The original null-clock fixture is kept as the missing-clock test case.

- **Recovered clocks** (`scripts/research/epa/recover_postseason_clock.py`, pin `conf/research/epa/postseason_clock_recovery.json`, [evidence](cfbfastr-epa-evidence/clock-recovery.md) ([JSON](cfbfastr-epa-evidence/clock-recovery.json))). The raw Bronze bytes confirm the cause: every postseason capture stores `clock` as text such as `"{'minutes': 13, 'seconds': 52}"`. Each capture is checked before anything is written: SHA-256 verified, listed in the plays manifest, and requested with `season_type=postseason`. Its table is written create-once to `source/clock-recovery/<season>-<capture_id>.parquet` in the lab root, with a receipt.

  | Season | Postseason capture | Rows | Recovered | Still null | Out of range | Parse failures |
  |---|---|---:|---:|---:|---:|---:|
  | 2015 | `c1890243…` | 7,771 | 7,771 | 0 | 0 | 0 |
  | 2016 | `02b81ffe…` | 7,540 | 7,540 | 0 | 0 | 0 |
  | 2017 | `1d227f46…` | 7,427 | 7,427 | 0 | 0 | 0 |
  | 2018 | `b99975ee…` | 6,968 | 6,968 | 0 | 0 | 0 |
  | 2019 | `40871440…` | 7,184 | 7,184 | 0 | 0 | 0 |
  | 2021 | `abc0e7a8…` | 6,865 | 6,865 | 0 | 0 | 0 |

  - **Join.** Every season joins one-to-one to Silver `plays` on `(season, game_id, play_id)`, with no unmatched rows on either side.
  - **No remaining null clocks.** Once the recovered clocks are applied, no Silver clock in any of the six seasons is null and none conflicts. The other 15 captures in each season have no null clocks.
  - **No provider gap remains.** `apply_recovered_clock` (`src/cks_picks_cfb/epa/clock.py`) fills only null Silver clocks, refuses a conflict, a duplicate key or a half-null clock, and records `clock_source`.
- **Postseason parity, 2021** (local only; `CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6 uv run pytest tests/test_epa_sequence.py -k postseason`). The `--postseason` mode of the fixture scripts selects the 38 games from the postseason capture and checks that they are exactly the games in the recovered table. It writes the R reference create-once to `output/epa-r-reference/2021-postseason/`: 6,532 rows, R in 13 s, and a receipt that pins the clock-recovery table. EPA agrees within 1.8e-15, and the null masks match on every row, with zero mismatches. No row has `missing_input:clock`. The 89 NA-EPA rows are 75 `not_a_play` and 14 `overtime`.
- **Recovered-clock fixture.** The committed pair `tests/fixtures/epa/epa_clock_recovered_{input,expected}.csv` holds game `401331241`'s 138 v2 rows with recovered clocks, run through cfbfastR. It matches with zero mismatches; EPA agrees within 8.9e-16. Default-mode regeneration reproduces the four existing CSVs and the new pair byte for byte.
- **Collision resolution** (`build_states`, `_resolve_ties`). Tie groups come from `play_order.tie_groups`, and each group is chained from the play before it to the play after it. Only the order `-216`, `-217`, `-218`, `-219` passes, so the two tied plays are scored. Their EPA matches cfbfastR within 1.1e-16, and the resolved order is the same one cfbfastR uses.
  - **Conservative choices:** a group whose plays are not consecutive in play-ID order stays unresolved. A missing offense, yards-to-goal or yards-gained value fails the link. A neighbor play from the other offense (such as a kickoff) also leaves the group unresolved. The clock is compared only within one period.
- **Committed three games.** Divergent rows fall from 138 to 136, all `missing_input:clock` in the null-clock fixture, with no `unresolved_order`. Week 5 stays clean.
- **Known issue.** The Silver defect is [known issue 19](../../data/known_issues.md#19-postseason-play-captures-lose-the-game-clock-opened-2026-12-08) and a [deferred backlog](../../status.md#deferred-backlog) item. Silver, `byplay` and V5 lineage are unchanged.
- **Carried to later increments.**
  - The 2021 postseason games have `week == 1` in v2 and Silver (Silver `provider_week` is null for them). Any week-1 selection would mix them in, with null Silver clocks unless the recovered clocks are applied. Increment 4 must apply `apply_recovered_clock` wherever it reads postseason plays.
  - Check the 2026 postseason capture path before Increment 9.

### Increment 4: versioned play fields

- **Components.** `src/cks_picks_cfb/data/schema_contracts.py` and `src/cks_picks_cfb/data/silver/contracts.py` gain `byplay_epa` as a new base dataset with the additive contract `byplay_epa_v1`; `src/cks_picks_cfb/data/play_identity.py` lists it as requiring v2 play identity. New: `src/cks_picks_cfb/epa/fields.py`, `tests/test_epa_fields.py`.
- **Contract.** A companion dataset keyed by `(season, game_id, source_play_id)` from `byplay_v2`, with these columns:
  - `ppa`, copied unchanged
  - `ep_before`, `ep_after`, `epa`
  - `epa_eligible` (bool): `scrimmage_play_mask(byplay_v2)`, independent of whether EPA is present (a kick may carry EPA with `epa_eligible=False`)
  - `epa_missing_reason`, null when EPA is present; otherwise the closed vocabulary `overtime`, `not_a_play`, `unresolved_order`, `unresolved_transition` or `missing_input:{clock, play_text, play_type, down, distance, yards_to_goal, yards_gained, offense, score, pos_score_diff_start, new_distance, new_yardline, new_pos_score_diff_start}`
  - `epa_model_version`, formatted `cfbfastr-ep-<cfbfastR version>-<model sha12>`
- **Rules.** Missing EPA is never zero and never replaced by `ppa`. `byplay_v1`, `byplay_v2` and every other contract stay byte-unchanged.
- **Interface.** `attach_epa_fields(byplay_v2, epa_fields)` is the enriched play interface: it keeps every v2 column, value, dtype, index and row order, and adds only the six EPA fields. `build_byplay_epa(v2, plays, ...)` takes complete v2 game sequences (the engine reads neighbouring plays) and requires the caller to load recovery rows with `load_recovered_clock`; it finds the plays needing recovery by comparing Silver `__capture_id` with the season pin's postseason `capture_id`, and raises if any such play still lacks a clock.
- **Acceptance.** Schema tests check column types, the closed reason vocabulary, the rule that `epa` is null exactly when `epa_missing_reason` is set, and the unchanged hashes of existing contract definitions.
- **Validation.** `uv run pytest tests/test_epa_fields.py -q`; `make contracts-check` (it reads neither registry, so pytest guards the unchanged hashes).
- **Results (December 9, 2026).** Complete.
  - `byplay_epa_v1` is registered in `schema_contracts.py`, `silver/contracts.py` and `play_identity.py`; its schema SHA-256 is `eaedd5b23fded6bba332e7e5057d55dfd8debe8b1cf1c9520af3d42354c6e5c1`, pinned in `tests/test_epa_fields.py`. `EPA_MISSING_REASONS` (17 values) is defined in `schema_contracts.py` and re-exported by `epa/fields.py`, because importing `cks_picks_cfb.epa` from the schema module would pull in xgboost and cycle.
  - `build_byplay_epa`, `attach_epa_fields` and `validate_byplay_epa` are in `src/cks_picks_cfb/epa/fields.py`. `plays` is Silver-shaped (`play_id`, renamed to `source_play_id` in the join).
  - R parity with recovered clocks holds within 1e-5 on all three fixture games with identical null masks; clock-recovery guards, reason labels, eligibility, validation and attachment tests pass. Existing `byplay`/`drives` hashes and `SCHEMA_SHAS` are unchanged.
  - 235 passed, 2 skipped (lab-root-only tests) across the focused suites; `make contracts-check` passes.

### Increment 5: pilot and aggregation readiness (local lab root only)

- **Components.** New: `scripts/research/cfbfastr_epa_pilot.py`, `tests/test_cfbfastr_epa_pilot.py`. Outputs go under `CFB_LAB_LOCAL_ROOT` as create-once stages with receipts.
- **Stages.** The pilot runs in three stages, in order, and each must pass before the next:
  1. the hand-picked games from the fixtures
  2. one 2021 regular-season week
  3. the full 2021 regular season, including the collision game `401310699`, reported explicitly
- **Report for each stage.**
  - Require identical keys and row count to pinned or rebuilt v2. Compare v1 and v2 by mapped game, drive and play sequence, accounting explicitly for each provider ID at a collision. Outside `401310699` the 2021 play sets must match per the [October invariance proof](../2026-10-08/repair-track-evidence/invariance-proof-v2.json).
  - Require exact PPA values and null masks against v2 and all unambiguously mapped v1 rows.
  - Counts of plays with both measures, PPA only, EPA only and neither, each with its reasons.
  - Disagreement (EPA − PPA) by down, distance bucket, field-position bucket, clock bucket and turnover type.
  - The 25 largest disagreements, each traced to its game-state evidence (state before, state after, the play text and the PPA source).
  - EPA and PPA coverage by situation, team and game.
  - Where missing EPA concentrates: by team, conference, field position, down and game situation.
  - The percentage of complete possessions and of complete team-games.
  - A comparison of two exclusion policies: excluding incomplete possessions versus excluding incomplete team-games.
  - What each exclusion policy does to team rankings and sample sizes.
  - A reconciliation of scoring plays, turnovers and possession changes.
- **Why the coverage reporting.** Increment 1 found no clock on 5,009 of 110,979 eligible 2021 plays (4.5%). Charts average whatever values exist, while possession measurements void a team-game when one eligible value is missing. Replacing PPA with EPA without a deliberate policy could remove a large share of possession statistics. The policy is chosen from this evidence at the decision gate, not assumed.
- **Acceptance.** All three stage reports exist, identity and PPA are exact, and no write goes outside the lab root. The runner refuses any season other than 2021 and any non-local storage.
- **Validation.** `uv run pytest tests/test_cfbfastr_epa_pilot.py -q`. A negative test checks that the runner refuses R2 storage.

### Increment 5 results

Run 2026-12-09 from commit `feat(epa): add 2021 epa pilot runner`, clean tree, local lab root only. All three stages passed every hard check (companion keys, identity, exact PPA, R parity); the fixtures rerun returned the existing stage unchanged. Reports are copied byte-identical to [`cfbfastr-epa-evidence/pilot/`](cfbfastr-epa-evidence/pilot/) and verified against the receipt SHAs.

| Stage | Identity | Games | Plays | Passed |
|---|---|---|---|---|
| fixtures | `epa-pilot-2021-fixtures-bafc419a710a` | 3 | 485 | yes |
| week5 | `epa-pilot-2021-week5-5ed2411d7afe` | 61 | 10,415 | yes |
| regular-season | `epa-pilot-2021-regular-season-e85d3252d4b0` | 849 | 144,296 | yes |

Headline figures, regular season:
- **Coverage.** Of 105,970 eligible plays, 105,601 have both EPA and PPA, 257 EPA only, 104 PPA only and 8 neither. Missing eligible EPA is 112 plays (0.11%): 103 `missing_input:play_text`, 3 `missing_input:new_yardline`, 6 `not_a_play`.
- **Completeness.** 99.47% of possessions and 96.76% of team-games are complete.
- **Exclusion policies** (rank correlation against all-available-plays, over surviving teams): excluding incomplete possessions keeps 105,148 eligible plays, loses no team, rho 0.9958 (227 teams); excluding incomplete team-games keeps 102,077, loses Montana State, 24 teams lose more than 10% of eligible plays, rho 0.9938 (226 teams).
- **Disagreement (EPA minus PPA).** Mean −0.128, mean absolute 0.430 over 105,601 plays; interceptions −1.50 and fumbles −2.06 on average; the 25 largest are scoring returns and fumbles where PPA and EPA score the after-state differently.
- **Reconciliation findings.** 130 scoring-flag mismatches (kickoff-return touchdowns and two-point plays counted by v2 only; some penalty-nullified touchdowns and field-goal text by the engine only), 2,171 turnover mismatches (all engine-only), and 18,476 possession-change mismatches (definitions differ by design).

Open finding for the owner: v2 `field_position_bin` is `unknown` on every regular-season eligible play, so the field-position tables carry no information. The report does not fabricate a substitute; fixing it is a v2 enrichment question, not part of this pilot.

The first fixtures receipt (`epa-pilot-2021-fixtures-e30d0de1ca95`) predates a one-line dtype fix in the runner (week 5 failed on nullable integer columns before any week 5 write). It stays in the lab root unreferenced; the stages above chain from the fixed code.

### Decision gate

**2026-12-09 — Go to planning.** The owner delegated the gate decision in this review. Sol may draft the second contract for descriptive adoption, Increments 6–10. Implementation requires approval of that contract.

**Approved missing-data policy.** Use complete possessions for descriptive EPA aggregates. A possession enters when it has at least one eligible play and every eligible play has EPA. One missing eligible EPA excludes that possession from both numerator and denominator. Retain the other complete possessions in the team-game. Compute EPA per play from summed eligible EPA divided by retained eligible plays, and EPA per possession using the retained possession count. Pool those components at higher levels. A zero denominator yields null. Keep all original play rows and missing reasons, and report eligible, valued and retained play counts plus complete, incomplete and zero-eligible possession counts so readers can see the exclusions.

**Evidence.** All 357 eligible fixture plays were retained under either policy. In Week 5 the possession policy kept all 122 team-games, while whole-team-game exclusion removed five. Across the regular season, 112 of 105,970 eligible plays lacked EPA. Excluding 100 incomplete possessions retained 105,148 plays, all 1,698 eligible team-games and all 227 teams. Whole-team-game exclusion retained 102,077 plays and removed Montana State. Two teams lost over 10% of eligible plays under the selected policy, compared with 24 under whole-team-game exclusion. Rank correlation with all available plays was 0.9958 under the selected policy. Keys and PPA agreed on the declared populations. R parity was verified on fixtures and Week 5. [Fixtures](cfbfastr-epa-evidence/pilot/fixtures.md) · [Week 5](cfbfastr-epa-evidence/pilot/week5.md) · [Regular season](cfbfastr-epa-evidence/pilot/regular-season.md)

**Carry into the second contract.** Field-position coverage and bias remain unknown because every eligible regular-season row has an unknown bin. The possession rule can be selected from observed coverage and retention. Before interpreting or publishing field-position splits, validate a documented offense-relative bin against source yards to goal, including direction, boundary cases and unknowns, and repeat the coverage comparison. Keep the pinned pilot evidence intact. Use the existing possession ledger for grouping and scoring attribution. The 130 scoring, 2,171 turnover and 18,476 possession-change flag differences measure disagreement between definitions. Require keyed aggregation fixtures for scoring returns, fumbles and changes of possession, including offense/defense reconciliation, in the second contract.

## Adoption roadmap (increments 6–10, outline only)

This summarizes the owner's December 8 plan so the second contract starts from it. It is not approved for implementation; authorization comes only from that second contract, after a go at the decision gate. That contract is now [cfbfastR EPA adoption: descriptive contract](../2026-12-09/cfbfastr-epa-adoption.md) (approved December 9) and supersedes this outline.

| Increment | Work |
|---|---|
| 6 | Drive and possession EPA components on the existing possession ledger: EPA sum, eligible and valued play counts, missing counts and coverage, EPA per play and per possession, complete and incomplete possession counts. Apply the approved missing-data policy; existing scoring attribution and points per possession stay unchanged. |
| 7 | Team-game and team-season aggregation (EPA per play and per possession, plus passing, rushing and early-down EPA per play, offense and defense). Register independent EPA definitions in the metric registry and retire the PPA alias for new descriptive datasets. Build cumulative values from pooled numerators and denominators; offense reconciles with opposing defense; future games cannot change earlier weekly snapshots. |
| 8 | Opponent adjustment reusing `src/cks_picks_cfb/charts/adjusted_epa.py` and the existing iterative adjuster, applied exactly once at the measurement layer, with raw, venue-neutral, adjusted and ranked values kept separately and kept apart from V5 rating inputs. |
| 9 | After the verified December 13 close: 2026 rebuild from pinned sources and integration into preparation and incremental updates, a versioned serving projection with EPA provenance, a Neon storage estimate before staging and a Preview rehearsal. Any unexpected change to V5 predictions, grades, ratings, results or unrelated measures blocks the release. |
| 10 | Website migration (teams, matchups, graphs, exports, methodology) with release-aware metric labels so archived PPA releases stay accurately labeled. Validated with fixture tests, real Preview queries, browser tests and `make web-e2e`. Production activation needs separate owner approval, the existing release gates and a verified rollback target. |

**Program completion criteria (as the owner listed them).** The program is complete when:
- independent EPA is generated automatically from enriched plays
- drive, game and season measurements reconcile
- raw and opponent-adjusted EPA are available
- the entire 2026 public website uses the new descriptive EPA
- original PPA remains available for lineage and diagnostics
- accepted V5 forecasts and the official 2026 record are unchanged
- the production release and rollback path are verified

V6 Increment 4 resumes afterward (decision 7).

## Validation

- Each increment: its focused tests, `git diff --check` and `uv run mkdocs build --strict`.
- Increments 2–5: `make check` before merging into local `dev`.
- Recovery: every pilot stage is create-once. A rerun with the same inputs refuses or returns the existing stage, never overwriting it.

## Handoff/amendments

- **Resume gate.** Owner approval received. Commit the corrected plan separately before starting the local audit. Unavailable source pins block completion of Increment 1. Record partial findings while access is pending. Increments 2–5 each run in their own implementation session with `.agent/skills/implement-plan/`.
- **Amendments.** A mechanical amendment may proceed when architecture, interfaces, scope and acceptance stay unchanged. Any stop gate, a change to the model file location or a field-goal model treatment is material and returns to Sol. Record each amendment's reason, previous approach, revised approach and impact here.
- **Amendment 1 (December 8, 2026, owner).**
  - **Reason:** the owner redefined the destination. Independent EPA becomes the standard descriptive measurement, replacing PPA in newly published descriptive surfaces, whether or not it improves predictions.
  - **Previous approach:** a research pilot with an exit gate and an optional second contract for increments 6–10.
  - **Revised approach:** a pilot toward descriptive adoption. Increment 5 adds coverage, missingness, completeness, exclusion-policy and reconciliation reporting; the exit gate becomes a decision gate that also approves the missing-data policy; decisions 7 (priority) and 8 (holdout separation) are added; increments 6–10 are outlined.
  - **Impact:** no completed work is repeated; the Increment 2–4 technical design is unchanged apart from the carried missingness item in Increment 3 and the interface note in Increment 4; V6 Increment 4 is deferred until the public EPA migration is verified in production.
- **Amendment 2 (December 8, 2026, owner).**
  - **Reason:** three facts found while pinning. (1) The live cfbfastR booster was retrained on 2026-12-01 over 2004–2026, so the 2026 holdout is inside its window, contrary to decision 1. (2) XGBoost EP scoring exists only in unreleased cfbfastR 3.1.0 on GitHub; CRAN 3.0.0 still scores EP with the retired `nnet` model. (3) xgboost was installed locally but not declared.
  - **Previous approach:** pin the published model; install cfbfastR from CRAN; the Components list did not name `pyproject.toml`.
  - **Revised approach:** pin the 2004–2025 booster from sportsdataverse-py history (owner choice, decision 1 unchanged); install cfbfastR from commit `cd679d31` with its dependencies from CRAN, outside the repository (owner choice); declare `xgboost==3.1.1` in `pyproject.toml` and `uv.lock`, which on Linux x86_64 also pulls `nvidia-nccl-cu12`; exempt the pinned boosters from the 1,000 KB pre-commit size check.
  - **Impact:** architecture, interfaces, scope and acceptance are unchanged. EP values differ from what today's live cfbfastR and sportsdataverse-py publish, by the difference between the two boosters.
- **Amendment 3 (December 8, 2026, owner).**
  - **Reason:** Increment 2 left three choices open for Increment 3: the field-goal treatment, how a missing clock counts toward parity, and which rows feed the engine.
  - **Previous approach:** Increment 3 named only `state.py` and its tests; field-goal treatment was reserved as a material choice; the parity rule required identical missingness without saying how cfbfastR's scoring of a missing `TimeSecsRem` counts.
  - **Revised approach:**
    1. **Field-goal and extra-point attempts.** Port cfbfastR's make/miss mixture (`epa_fg_probs()`) with the pinned `fg_model.ubj` and its era one-hot cut at 2006/2013/2020. On these plays FG = make probability + (1 − make probability) × the missed-kick state's Opp_FG. The missed-kick state is the opponent's ball at 100 − (yards to goal + 8), first and 10, 5.065401 seconds less, score difference negated. When the missed-kick state has 0 or fewer seconds left, its probabilities are zero, so FG equals the make probability (cfbfastR `R/pbp_create_epa.R:459-464`; the owner's summary read "every probability is zero", and the port follows the R reference).
    2. **Missing clock.** EPA is null with reason `missing_input:clock`; the state is never scored through xgboost's missing-value branch. Parity treats "R had `TimeSecsRem` or `new_TimeSecsRem` NA" as the matching condition for these rows and counts them as a documented divergence.
    3. **Input rows.** Only `byplay_v2` rows, joined one-to-one to Silver `plays`, feed the engine in Python and in R alike. The committed fixtures stay as they are.
  - **Components added:** `src/cks_picks_cfb/epa/sequence.py` (sequence EPA, with tests in `tests/test_epa_sequence.py`) and an `FGModel` loader in `src/cks_picks_cfb/epa/model.py`, pinned by SHA-256 like `EPModel`. A local-only `--week` mode in the fixture scripts writes a create-once 2021 week-5 R reference under `CFB_LAB_LOCAL_ROOT`, never committed.
  - **Impact:** architecture, scope and acceptance are unchanged. The missing-clock rows are the one documented exception to identical missingness.
- **Amendment 4 (December 8, 2026, owner).**
  - **Reason:** Increment 3 left 138 rows of the committed fixture where cfbfastR scores EPA and the port gives null: 136 `missing_input:clock` in game `401331241` and 2 `unresolved_order` for collision plays `-217` and `-218` in game `401310699`. Both groups are recoverable from evidence the project already holds.
    - **Missing clock is a capture-format defect, not a provider gap.** In each mirrored season (2015–2019, 2021), exactly one of the 16 Silver `plays` captures has every clock null: the postseason capture (in 2021, `abc0e7a8515344a7a8ed246347faeae8`, 6,865 rows; all 38 null-clock games are exactly the 38 postseason games). Postseason plays were captured as flat CFBD records (`scripts/pipeline/capture_data_first_phase2.py:49`, `to_dict()`), so `clock` is a nested `{minutes, seconds}` dict. `parquet_bytes` (`src/cks_picks_cfb/data/lake.py:515-537`) stringifies every object column with `str(value)`, and `normalize_plays` (`src/cks_picks_cfb/data/silver/builders.py:291-295`) keeps `clock` only when it is a `Mapping`, so the text is silently dropped. Regular-season captures wrap the whole record in `provider_record`, which is stringified as a unit and re-parsed with `ast.literal_eval`, so their clocks survive. Increment 1's "4.51% of eligible plays have no clock" is therefore entirely postseason.
    - **The collision order is provable.** `-217` (3:41, 2nd and 21 at the 92, gains 6) produces exactly `-218`'s start state (3:10, 3rd and 15 at the 86), and the punt `-219` follows. The reverse order is inconsistent. The provable order is also the order cfbfastR used.
  - **Previous approach:** missing clocks stayed `missing_input:clock`; every play flagged by `flag_unresolved_plays` was quarantined as `unresolved_order`.
  - **Revised approach:**
    1. **Clock recovery, all six seasons.** Recover postseason clocks read-only from the raw Preview Bronze captures, verified by SHA-256 and parsed with `ast.literal_eval` (anything other than a `{minutes, seconds}` literal is refused), and mirror them create-once to the lab root at `source/clock-recovery/<season>-<capture_id>.parquet` with a receipt. Recovered values come from the provider capture; they are not imputed. Parity is proven on 2021 (the pilot season); 2015–2019 get recovery and coverage evidence only. `apply_recovered_clock` fills only null Silver clocks, joins one-to-one on `(season, game_id, play_id)`, refuses a conflict with a non-null Silver clock and records `clock_source` (`silver`, `raw_capture` or null).
    2. **Tie resolution in the EPA layer only.** In `build_states`, a tie group from `flag_unresolved_plays` of at most four plays is resolved when exactly one permutation chains consistently from the play before to the play after: same offense on each consecutive pair, `next.yards_to_goal == prev.yards_to_goal − prev.yards_gained`, and a clock that never increases where both are present. Otherwise the group stays `unresolved_order`. `src/cks_picks_cfb/data/play_order.py` and V5 lineage are untouched.
    3. **Silver defect deferred.** The `parquet_bytes` and Silver builder defect is recorded as a known issue and a backlog item. It is Silver and V5 lineage, which this contract excludes, so it is not fixed here.
  - **Components added:** `src/cks_picks_cfb/epa/clock.py` (`apply_recovered_clock`, tests in `tests/test_epa_clock.py`); `scripts/research/epa/recover_postseason_clock.py` with its pin `conf/research/epa/postseason_clock_recovery.json` and evidence `cfbfastr-epa-evidence/clock-recovery.{md,json}`; a local-only `--postseason` mode in the fixture scripts writing a create-once 2021 postseason R reference to `output/epa-r-reference/2021-postseason/`; a committed recovered-clock fixture pair `tests/fixtures/epa/epa_clock_recovered_{input,expected}.csv` for game `401331241`. The four existing fixture CSVs stay byte-identical, and the null-clock fixture remains the missing-clock test case.
  - **Changed quarantine rule:** `unresolved_order` now applies only to tie groups that state-chain evidence cannot resolve to a single order.
  - **Impact:** architecture and acceptance are unchanged. Missing-clock rows shrink to genuine provider gaps; the collision plays are scored in cfbfastR's order.
- **Amendment 5 (December 9, 2026, owner).**
  - **Reason:** Increment 4 planning found that the contract's reason vocabulary named a value the code never emits (`model_ineligible`), omitted `missing_input` fields it does emit, did not name the schema registry `schema_for` consults, and left eligibility, clock-recovery ownership and input scope open.
  - **Previous approach:** the vocabulary above; only `silver/contracts.py` named; "enriched play interface" undefined.
  - **Revised approach:**
    1. **Eligibility.** `epa_eligible = scrimmage_play_mask(byplay_v2)` (`keep_overtime=False`), independent of EPA presence.
    2. **Reason vocabulary.** As emitted by the code: `overtime`, `not_a_play`, `unresolved_order`, `unresolved_transition`, `missing_input:<field>` for the fields listed in Increment 4; `model_ineligible` is dropped. This changes the new schema's hash only; nothing is published yet.
    3. **Registries.** `byplay_epa` is a new base dataset in both `schema_contracts.py` and `silver/contracts.py`. `make contracts-check` reads neither, so pytest guards the unchanged hashes.
    4. **Interface.** `attach_epa_fields` as described in Increment 4.
    5. **Clock recovery.** The caller loads the table with `load_recovered_clock` (SHA-256 and row count verified); the builder independently identifies plays needing recovery by `__capture_id` and raises if any remains null.
    6. **Input scope.** Complete v2 game sequences only; pre-filtering to eligible plays would change EPA.
  - **Impact:** architecture and acceptance unchanged; the schema hash of the not-yet-published `byplay_epa_v1` reflects the revised vocabulary.
- **Amendment 6 (December 9, 2026, owner).**
  - **Reason:** Increment 5 planning left four mechanics open.
  - **Revised approach:**
    1. **Stage 2 week.** 2021 week 5: 61 regular-season games and 10,415 plays, with an existing local R reference.
    2. **Report copies.** Reports are written in the lab and committed as byte-identical copies under `cfbfastr-epa-evidence/pilot/`, verified against the receipt SHAs.
    3. **Completeness.** A possession or team-game is complete when every `epa_eligible` play in it has non-null EPA.
    4. **`score_v2_plays`.** `fields.py` exposes the engine call (join, clock recovery, coverage guards, sequence EPA) separately from `build_byplay_epa`, whose output and schema hash are unchanged. `sequence_epa_trace` adds `ep_after_rule` and `ep_after_next_key` so each top-25 entry traces to the rule that produced its `ep_after`.
  - **Impact:** architecture, interfaces, scope and acceptance unchanged.
