# V6 research foundation: scoring, ledger, forecast parent, overtime facts and classification

- **Status:** Implemented
- **Created:** 2026-11-29
- **Planner:** Sol
- **Approval source:** Owner approved in the 2026-11-29 planning session, including two design choices: one immutable ledger object per look, and a dyadic-robust team-clustered SE.
- **Baseline:** Local `dev` at `d21ac882`. [Readiness review](../../planning/v6-probabilistic-readiness-2026-11-29.md) (Tier 1 items 2–4, Tier 2 items 6–7, Section 6), [F5 contract](f5-predictive-distributions.md), [G1 contract](g1-postgame-win-expectancy.md), [protocol](../2026-11-12/02-offseason-research-protocol.md) and `conf/research/offseason_2027/protocol.yaml`.
- **Implementation log:** `session_logs/2026-11-29/06-v6-research-foundation.md`.
- **Commit policy:** Separate local planning commit. Terra commits locally on `dev` as tasks complete. Do not push while a weekly run is in progress or before `dev` is reconciled with `origin/dev`.

## Goal and acceptance

Build five tested, read-only research foundations that F1–F5, G1 and the holdout workflow will share, so every family uses identical scoring math, look accounting and inputs. Done when:

1. `ratings_lab.scoring` implements every function in Task 1, fixture tests pass, and the lab-data parity test reproduces the recorded P1/P6 values and asserts the corrected MDEs.
2. `ratings_lab.ledger` writes hash-chained, create-once look entries to the local lab store or `R2LabStore`, and refuses every invalid entry listed in Task 2.
3. `ratings_lab.forecast_parent` defines `forecast_parent_v1` and a validator that F5 §1 rows pass and every listed defect fails.
4. `scripts/research/build_overtime_facts.py` writes a hashed fact table and quarantine report for all ten development seasons from the read-only Preview lake.
5. `scripts/research/build_classification_crosswalk.py` writes a hashed team crosswalk, a game-population table and explicit quarantine counts for all ten seasons.
6. `scripts/research/run_probabilistic_probes.py` is byte-identical to baseline and `--check` still reports MAE 13.34 over 2,998 games.
7. `make check` and `git diff --check` pass, and the diff touches only the paths allowed under Scope.

## Baseline and constraints

**Scope (write set):** `src/cks_picks_cfb/ratings_lab/` (new modules `scoring.py`, `ledger.py`, `forecast_parent.py`, `game_facts.py`, and exports added to `__init__.py`); `scripts/research/` (two new builders, plus an optional `scripts/research/README.md` entry); `tests/ratings_lab/` (new test files); this contract and the implementation log; lab outputs under `<lab-root>/output/ratings-lab/v1/v6-foundation/` and `.../ledger/`.

**Forbidden:** `scripts/research/run_probabilistic_probes.py` (frozen), `scripts/ops/`, `scripts/pipeline/`, `src/cks_picks_cfb/season/`, `contracts/`, `web/`, `conf/research/offseason_2027/protocol.yaml`, every other existing module (`artifacts.py`, `evaluation.py` and `error_slices.py` are read and imported, not edited), Neon, the lake (read-only), and production buckets. Running `scripts/ops/with_preview_env.sh` as a read-only credentials wrapper is allowed; editing it is not.

**Data boundary:** development seasons 2015–2019 and 2021–2025, regular season only. No 2020, no 2026, no postseason, no market data. The CFBD postgame win probability, Elo and excitement columns are never projected into any output. There is no G1 benchmark join and no 2022–2025 model scoring. The parity test re-reads only the already-recorded P1/P6 inputs, which is reproduction rather than a new look, so it does not go in the ledger.

**Facts verified during planning:**

- The lab stores are create-once. `LocalLabStore` and `R2LabStore.create_once` (`src/cks_picks_cfb/ratings_lab/artifacts.py:61-127`) can never append, and `ResearchStorage.write` only accepts keys under `ratings-lab/v1/`.
- Probe parity traps in `scripts/research/run_probabilistic_probes.py`: seed `20261129` (not the protocol `20260928`); clip `EPS = 1e-9` (not `[0.001, 0.999]`); one `default_rng` consumed in sequence across metrics, so indices are **not** common across metrics; each replicate draws `rng.integers(0, k, k)` in its own call; block SE uses `np.std` with ddof 0; log loss and Brier resample only the blocks of decisive games; the MDE scale `sqrt(2998/n)` at line 361 is the reciprocal. Seed, clip and the index source must therefore be parameters, and the index generator must draw one replicate per call.
- The overtime source exists. The sealed Silver `fbs_involved_games` (reached through `_core_eligibility_refs(source, _load_manifest(storage, "repair"))`, as in the probe's P5 path) carries `home_line_scores`/`away_line_scores` (JSON strings), `home_points`/`away_points`, `home_id`/`away_id`, per-game `home_classification`/`away_classification`, `population` (`fbs_fbs`/`fbs_fcs`), `classification_unresolved` and `season_type`. Cached 2021–2025 copies show line scores for every completed game (the one malformed 2024 row is incomplete), and 4 to 13 periods. The same frame also carries CFBD postgame win probability and Elo, so the builders must project an allowlist.
- The crosswalk source exists. `~/cfb_ratings_lab_v6/source/cfbd-2026-11-15/teams_{2015..2019,2021..2025}.json` hold all ten CFBD `/teams` pulls, with SHA-256s in `sha256_teams_2015_2019.json` and `sha256.json`. Spot checks confirm they are season-specific (Coastal Carolina FBS from 2017, Liberty 2018, James Madison 2022, Sam Houston 2023, Delaware and Kennesaw State 2025). `src/cks_picks_cfb/data/evidence_audit.py:325-380` already resolves game classification first, falls back to the team lookup, and records disagreements; the crosswalk mirrors that rule.
- Reusable code: `canonical_json`/`sha256`/`ResearchStorage`/`ReadOnlySource` (`artifacts.py`), the Preview read-only wrapper `_lake_source()` pattern (probe lines 470-491), `read_dataset` (`cks_picks_cfb.data.lake`), the block-bootstrap convention in `evaluation.paired_comparison` (`evaluation.py:481`), the 2020/2026 guard in `error_slices.require_development_view`, and `DEVELOPMENT_SEASONS`/`FORBIDDEN_SEASONS` (`cks_picks_cfb.data.data_first_phase2d`).

**Stop gates (return to Sol):** a sealed Preview ref is missing for any development season; line scores are absent for a whole season; parity cannot be reached with the operations described; any change appears necessary in a forbidden path.

## Ordered changes

### Task 1. Shared scoring module: `ratings_lab/scoring.py`

Pure NumPy/SciPy functions over arrays. No I/O.

| Function | Contract |
|---|---|
| `gaussian_crps(mu, sigma, y)` | Closed form `sigma*(z(2Φ(z)−1) + 2φ(z) − 1/√π)`. Rejects non-finite values or `sigma <= 0`. |
| `integer_crps(support, pmf, y)` | `Σ_k (F(k) − 1[y ≤ k])²` over unit thresholds of an integer support. Adds `|y − nearest support edge|` when `y` lies outside the support (each missing unit threshold contributes 1). Requires the pmf to be non-negative and to sum to 1 within 1e−9. A point mass returns `|y − k0|`. |
| `win_probability(mu, sigma)` | `Φ(mu/sigma)`, with home minus away sign convention. |
| `log_loss(p, y, clip=(0.001, 0.999))` | Clips to `[lo, hi]`; `clip` also accepts a scalar `eps` meaning `[eps, 1−eps]` (the parity test passes `1e-9`). Brier and reliability always use unclipped `p`. |
| `brier(p, y)` | `(p − y)²`. |
| `recalibration(p, y, clip=...)` | Logistic regression of `y` on `logit(p)` by maximum likelihood (BFGS from `[0, 1]`). Returns intercept and slope. |
| `equal_tail_interval(...)` / `interval_coverage_width(lower, upper, y, level)` | Equal-tail quantiles for Gaussian and integer-PMF forecasts, plus empirical coverage and mean width. 90% is the default level. |
| `block_index_matrix(blocks, replicates=2000, seed=20260928, rng=None)` | Unique sorted season-week blocks; replicate `b` is `rng.integers(0, k, k)` drawn in its own call. Returns a `(replicates, k)` matrix that all arms and metrics of one family share (common indices). Passing `rng` lets the parity test reproduce sequential consumption. |
| `block_bootstrap(diff, blocks, index_matrix)` | Whole-block, game-weighted replicate means `sums[pick].sum()/counts[pick].sum()`; SE as `np.std` with ddof 0; two-sided 95% quantiles with the default linear method. Raises if the matrix was built for a different block set. |
| `paired_summary(diff, blocks, index_matrix, team_home, team_away, n_target=None)` | Returns n, mean, per-game SD (ddof 1), game-level SE, block SE, block 95% interval, design-effect ratio, game-level 95% interval (sensitivity), dyadic team-clustered SE and 95% interval (sensitivity), observed MDE and projected MDE. |
| `dyadic_team_se(diff, team_home, team_away)` | With `e = diff − mean`, `V = eᵀ S e / n²`, where `S = (A @ A.T > 0)` is clamped to 0/1. `A` is the sparse game-by-team incidence matrix, so the raw `A @ A.T` holds 2 on the diagonal and on rematch pairs, and those must not be double-counted. `S[g,h] = 1` when games `g` and `h` share at least one team ID across all seasons (including `g = h`). Guard: a non-finite or negative `V` raises; if `V` falls below the game-level variance `Σe²/n²`, the result is floored at it and the floor is flagged in the output. The interval is mean ± 1.96·SE. |
| `mde(block_se, n_observed, n_target=None, z=1.96+0.8416)` | `z * block_se * sqrt(n_observed / n_target)`. Equals the observed MDE when `n_target` is None or equals `n_observed`. |
| `within_season_permutation(frame, columns, seed)` | Seeded permutation of the named shape-input columns within each season. Frozen means are left untouched. A helper re-centers a discrete PMF to its frozen mean through an exponential tilt (log-sum-exp; mean agreement within 1e−8). |

**Fixture tests** (`tests/ratings_lab/test_scoring.py`): integer CRPS of a point mass equals absolute error, including outside the support; integer CRPS of a fine discretised Gaussian converges to the Gaussian closed form; Gaussian CRPS matches numerical integration; log-loss clipping at both bounds; recalibration recovers known slope and intercept on simulated data; coverage of a known interval; the bootstrap is deterministic under the seed and indices are identical across two arms; the block-set mismatch raises; projected MDE falls as `n_target` grows and equals the observed MDE at `N = n`; the dyadic SE equals the game-level SE when no two games share a team, and exceeds it with positively correlated shared-team games; a rematch pair counts once, not twice; negatively correlated shared-team fixtures trigger the floor flag; the permutation stays within season, keeps each mean, and is seed-deterministic; 2020/2026 inputs are not this module's concern (callers guard).

**Lab parity test** (`tests/ratings_lab/test_scoring_probe_parity.py`). Skipped unless `CFB_LAB_LOCAL_ROOT` points at a root containing the two probe parquets and `output/probabilistic-probes-2026-11-29/probe_report.json`. It imports the frozen probe module via `importlib`, without modifying it, to rebuild `wide`, the priors frame and `binned_sigma`. It then recomputes with `scoring` using `clip=1e-9` and one `np.random.default_rng(20261129)` consumed in the probe's order: P6(a) log_loss, brier, crps, mae, then P6(b) in the same order, each built by `block_index_matrix(..., rng=rng)` on that metric's block set (decisive-only for log loss and Brier). Assertions:

- P1 FBS-vs-FBS and FCS-involved `n`, Brier, log loss and base-rate log loss, and every P6 `n`, `mean_diff`, `per_game_sd`, `game_level_se`, `season_week_block_se` and `block_ci95` equal the recorded report, with `abs_tol=1e-12` covering float round-off only. P1 recalibration slope and intercept agree within 1e−6 (optimizer tolerance).
- Corrected projected MDE = recorded `mde_80pct_at_n_2998_block × 2264/2998` (rel 1e−12) for every P6 metric. Rounded P6(b) values are log loss 0.0017, Brier 0.0006 and CRPS 0.0167.
- The probe file's SHA-256 equals the baseline value recorded in the implementation log (frozen check).

### Task 2. Experiment ledger: `ratings_lab/ledger.py`

- Entry key: `ratings-lab/v1/ledger/<protocol_id>/<look_count:06d>.json`, written with `ResearchStorage.write` (create-once). The payload is canonical JSON with `schema_version: "research_ledger_entry_v1"`, the six `protocol.yaml` ledger fields (`run_id`, `commit`, `protocol_hash`, `family`, `arm`, `look_count`), plus `protocol_id`, `recorded_at` (UTC), `previous_entry_sha256` (null for look 1) and an optional `metadata` object.
- `required_fields()` reads `ledger.fields` from `protocol.yaml` at runtime, so the code never duplicates the list.
- `protocol_hash` is SHA-256 of the raw bytes of `conf/research/offseason_2027/protocol.yaml` at `commit` (`git show <commit>:<path>`). The writer recomputes it and refuses a missing, malformed or mismatched value. It also refuses a `protocol_id` that differs from the file's.
- `append(storage, entry)`: reads entries 1..n until the first missing key (missing means `FileNotFoundError` locally, or `NoSuchKey`/404 on R2; any other error propagates). It verifies each payload and the hash chain, then requires `entry.look_count == n + 1` and writes entry `n + 1` with `previous_entry_sha256` set. A gap, a duplicate, a non-monotonic count, a broken chain or a concurrent writer (create-once conflict) raises. Empty `run_id`, `family` or `arm`, and a `commit` that is not a 40-hex SHA, are refused.
- `read_all` / `export_jsonl(storage)` return the verified chain; the export is a derived view and is never the source of truth.
- Storage comes from `open_research_storage()`: R2 lab when `CFB_R2_LAB_*` is provisioned, otherwise `CFB_LAB_LOCAL_ROOT` or a `--lab-root` CLI argument. There is never a hardcoded path.
- Tests (`test_ledger.py`, on `LocalLabStore` in `tmp_path` and a fake R2 client): sequential appends; missing or mismatched protocol hash refused; a look count that skips, repeats or decreases is refused; a tampered earlier entry breaks the chain; a concurrent duplicate write raises; the export round-trips.

### Task 3. Forecast-parent schema: `ratings_lab/forecast_parent.py`

The schema is `forecast_parent_v1`: one row per `(season, week, game_id)`.

| Field | Rule |
|---|---|
| `season`, `week`, `game_id` | Integers. Unique key. Season in the development set; 2020 and 2026 are refused. |
| `fold`, `fit_through_season`, `is_warmup`, `warmup_reason` | `fit_through_season < season`. Warm-up rows need a reason and are excluded from scoring helpers. |
| `cutoff_utc`, `kickoff_utc`, `inputs_available_at` | Timezone-aware UTC, with `inputs_available_at <= cutoff_utc < kickoff_utc`; otherwise the row is late and rejected. |
| `home_team_id`, `away_team_id` | Distinct integers. |
| `home_classification`, `away_classification`, `population` | `fbs`/`fcs`; `population` is `fbs_fbs` or `fbs_fcs` and must agree with the two classes. Anything else is rejected: builders quarantine first. |
| `home_completed_games`, `away_completed_games` | Uncapped non-negative integers counting completed regular-season games before kickoff. |
| `mu_margin` (home minus away), `mu_total` | Finite. |
| `margin_outcome_variance`, `total_outcome_variance` | Finite and > 0 (rolling earlier-season outcome variance). |
| `mean_components` | JSON object of finite numbers. If the manifest declares `mean_components_additive`, the values sum to `mu_margin` within 1e−9. |
| `fcs_mean_term`, `fcs_mean_term_applied` | Required and finite on `fbs_fcs` rows, applied exactly once. Otherwise the row carries `fcs_suppressed_reason` (validated as non-empty). |
| `code_sha256`, `input_sha256` | 64-hex strings equal to the manifest's values. |

- The manifest JSON holds `schema_version`, `producer`, `model_id`, `code_sha256`, `input_sha256` (a map), `fcs_mean_term_provenance` (orientation `home_minus_away_points`, `fit_through_season`, `parent_sha256`), `mean_components_additive`, row count, season/fold counts, and `rows_sha256` = SHA-256 of `canonical_json` over rows sorted by key.
- Outcomes never appear in the parent; they come from the separately keyed fact table in Task 4.
- `validate(rows, manifest) -> ValidationReport` lists every violation and raises on demand. `verify_completed_counts(rows, schedule)` recomputes FBS-side counts from `fbs_involved_games` and reports FCS-side counts as unverified, because the FCS teams' games against each other are not in that table.
- Tests (`test_forecast_parent.py`): a valid fixture passes; failures are raised for duplicate keys, late or naive cutoffs, `fit_through_season >= season`, a 2020 or 2026 season, unknown classification, population disagreement, team reversal (the sign of `mu_margin` flips and stays consistent), a missing FCS term without a reason, a non-additive component sum, a capped count (a count mismatch against a fixture schedule), and a hash disagreement.

### Task 4. Overtime and regulation-margin facts: `ratings_lab/game_facts.py` and `scripts/research/build_overtime_facts.py`

- Run with `zsh scripts/ops/with_preview_env.sh uv run python scripts/research/build_overtime_facts.py --lab-root <root>`. The source is `ReadOnlySource(R2LabStore(CFB_R2_PREVIEW_*))`, the output is `LocalLabStore(<root>/output)`, and refs come from `_core_eligibility_refs(source, _load_manifest(storage, "repair"))`: `fbs_involved_games`, `game_outcomes` and `plays` for each development season, read with `read_dataset`.
- Allowlisted columns only: keys, week, team IDs and names, `season_type`, `completed`, points, line scores, `period` (plays). Filter to completed regular-season games; a 2020, 2026 or postseason row reaching the core function raises.
- Pure core `build_game_facts(games, outcomes, plays)` produces one row per game: season, week, game_id, home/away IDs, final home/away points (from `game_outcomes`, cross-checked against `fbs_involved_games`), parsed integer line scores, `n_periods`, `overtime`, `ot_periods`, regulation home/away points, `regulation_margin`, `final_margin`, `plays_max_period`, `evidence` (`line_scores+plays` or `line_scores_only`), and `status` (`verified`/`quarantined`) with `quarantine_reason`.
- Quarantine reasons: unparseable or non-integer line scores, or NaN entries; unequal home/away period counts or fewer than 4 periods; a line-score sum that differs from the certified final on either side; disagreement between the two point sources; overtime without a tied regulation score; a 4-period game with a tied final; plays reaching period 5 or later in a 4-period game, or an overtime game whose plays stop at period 4.
- Writes `ratings-lab/v1/v6-foundation/overtime-facts/<identity>/facts.parquet` and `quarantine.json`, then publishes a stage via `publish_stage` with input ref SHA-256s, code SHA-256, per-season counts (games, overtime, quarantined by reason) and the facts content hash. `identity` = short hash of the inputs plus code. A rerun is deterministic and reuses the create-once objects.
- Tests (`test_game_facts.py`): regulation, single and multiple overtimes, a sum mismatch, NaN lines, overtime without a tie, a disagreement with plays, a missing-plays game marked `line_scores_only`, forbidden-season and postseason refusal, and no CFBD win-probability or Elo column in the output.

### Task 5. Classification crosswalk: `game_facts.py` (pure part) and `scripts/research/build_classification_crosswalk.py`

- Team source: `<root>/source/cfbd-2026-11-15/teams_<season>.json` for all ten seasons, read through `ResearchStorage.read_source` with the ten SHA-256 values pinned as constants in the builder (copied from `sha256_teams_2015_2019.json` and `sha256.json`). Game source: the same Preview `fbs_involved_games` refs as Task 4, under the same wrapper.
- Team crosswalk: `(season, team_id) → school, classification, conference`, with duplicate IDs refused.
- Game population rule (mirrors `evidence_audit.py`): game-level classification is primary, and the crosswalk is a cross-check and fallback. `population` is `fbs_fbs`, `fbs_fcs` or `quarantined`. Quarantine reasons: team ID missing from the season crosswalk; crosswalk and game classes disagree; `classification_unresolved`; a non-FBS opponent classed `ii`/`iii` (reported as `below_fcs` and kept out of both populations); disagreement with the captured `population`.
- Writes `ratings-lab/v1/v6-foundation/classification/<identity>/teams.parquet`, `game_population.parquet` and `quarantine.json` (counts by season, population and reason), plus a stage manifest holding all source hashes.
- Tests (`test_classification.py`): a season-specific transition fixture (a team FCS in year Y and FBS in Y+1), a missing team, disagreement, `ii`/`iii`, an unresolved flag, a duplicate team ID, and a pinned-hash mismatch refusal.

## Validation

- `PYTHONPATH=src:. uv run pytest tests/ratings_lab -q` passes. The parity test is run once with `CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6` and its pass recorded in the log.
- `CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6 uv run python scripts/research/run_probabilistic_probes.py --check` still reports MAE 13.34 over 2,998 games, and `git diff --stat dev -- scripts/research/run_probabilistic_probes.py` is empty.
- Both builders run twice, and the second run reports identical stage hashes. Per-season games, overtime counts and quarantine counts for all ten seasons, plus population counts, go in the implementation log.
- `make check`, `git diff --check`, and `git diff --name-only` limited to the Scope paths.

## Handoff/amendments

The owner approved this session; implementation starts in a fresh Terra task with the repository-local implement-plan skill and this exact path. No entry gate blocks it before 2026-12-13, because all of it is read-only lab work. Downstream work is out of scope: the earlier-fold V5 export needs its own F5 amendment, and the G1 matrices and the F5 construction code come later. A mechanical amendment (a naming, file-split or fixture detail) may proceed if recorded here with its reason, previous approach, revised approach and impact. Changes to metric definitions, the parity targets, the ledger fields or hashing, the schema fields, quarantine rules or the data boundary return to Sol.

### Implementation amendments (2026-11-29, mechanical; no design change)

Log: `session_logs/2026-11-29/06-v6-research-foundation.md`. Previous approach is the contract text above; each revision only fixes a detail the text left open.

1. **`integer_crps`:** the sum runs over thresholds `k = min … max−1`, plus `|y − nearest edge|` outside the support. This is the only reading that gives `|y − k0|` for a point mass. `y` must be an integer; a brute-force test checks it. Impact: none.
2. **`block_index_matrix`** returns a frozen `BlockIndex(blocks, matrix)` so `block_bootstrap` can reject a different block set. `equal_tail_interval` is split into a Gaussian and an integer-PMF function, and `within_season_permutation` permutes the named columns jointly. Impact: naming only.
3. **Ledger:** functions take an injected `ResearchStorage` and a protocol-bytes reader that defaults to `git show`; no CLI. `protocol_hash` is verified at `append` only, not on read. Impact: none.
4. **Forecast parent:** row `input_sha256` equals `sha256(canonical_json(manifest.input_sha256))`; `fcs_mean_term_applied` is an integer count (1 applied, 0 suppressed with reason); the team-reversal defect is caught by `verify_completed_counts`, which also checks home/away IDs; `rows_sha256` uses ISO-8601 UTC strings and null for NaN; 2026 is refused in addition to `FORBIDDEN_SEASONS` (2020). Impact: none.
5. **Parity test** pins the probe SHA-256 as a constant rather than parsing the log.
6. **Stage manifests** land under `ratings-lab/v1/runs/<identity>/` (fixed by `publish_stage`); data objects stay under `v6-foundation/`.
7. **Quarantine reasons:** captured `population == "unresolved"` gives `classification_unresolved`. The builders use one reason per game, first match wins, and the certified final is the `game_outcomes` points. `plays_missing_overtime` fires when an overtime game's plays top out below period 5. A team missing from the season crosswalk quarantines the game.
8. The optional `scripts/research/README.md` entry was not added.
9. **Dyadic floor flag:** the floor comparison uses a relative tolerance (`v < floor × (1 − 1e-9)`). With no shared teams `V` equals the floor in exact arithmetic, and summation-order round-off set the flag on the CI runner. The floor value and the SE are unchanged to within round-off.
