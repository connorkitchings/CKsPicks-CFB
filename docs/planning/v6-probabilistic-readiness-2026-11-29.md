# V6 probabilistic readiness

**Status:** Planning review, 2026-11-29. Documentation only: no code, model, configuration, data or production change is authorized by this page. Each item below that becomes work still needs its own approved contract.
**Scope:** what part of family F5 (the predictive-distribution layer) and diagnostic G1 (the postgame "deserved win" model) can start before the season closes, and what the data architecture needs to support them. Playoff work is out of scope.
**Constraint:** no significant data-architecture change for one more week unless it cannot affect the conference championship games (Week 14, 2026-12-05). Army-Navy (Week 15, 2026-12-12) and the final close (2026-12-13) follow.

Sources: [V6 research program](v6-research-program.md), [probabilistic modeling research](../research/probabilistic-modeling-2026-11.md), the approved contracts [F5 predictive distributions](../plans/2026-11-29/f5-predictive-distributions.md) and [G1 postgame win expectancy](../plans/2026-11-29/g1-postgame-win-expectancy.md), the [data architecture blueprint](data_architecture_blueprint.md), the [offseason backlog](offseason-2027-backlog.md) and the [direction memo](direction-2026-11-14.md).

**December 2 update.** The five shared research foundations have been implemented. The owner advanced the historical F3 pooled team-score comparison to increment 1. F5 scoring still requires the verified final close and the frozen F1–F4 forecast means. G1 scoring remains subject to its own post-close contract. The November 29 recommendations below describe readiness at that date. [Foundation contract](../plans/2026-11-29/v6-research-foundation.md) · [V6 roadmap](v6-roadmap.md)

## 1. Short answers

1. **Most of it does not have to wait.** The 2026-12-13 gate protects two things: the live pipeline and the 2026 holdout. Read-only lab work on 2015–2025 data touches neither. Two things do have to wait: (a) anything that edits `weekly_automation.py`, `build_season_revision.py`, `refresh_score_exceptions.py`, `prepare`, the schema or Neon, and (b) F5 scoring on 2022–2025 before the F1–F4 winner is frozen. Building tools, assembling data and running on synthetic fixtures spends nothing.
2. **The data architecture is mostly enough; it needs additions, not a redesign.** All ten development seasons (2015–2019, 2021–2025) already have plays and derived measurements in the Preview lake (`docs/data/historical_data_inventory.md:90-93`), and Operational V5 rating states plus the rebuild feature frame exist for all ten. The gaps are on the research side (storage, a shared forecast interface, a ledger, historical out-of-fold forecasts) plus three missing facts. The production serving side needs nothing until a candidate is promoted, and then only additive columns.
3. **Nothing here touches the season pipeline.** It can all start this week without risk to the championship games, as long as nothing is pushed to `dev` during a weekly run.

## 2. What to do, ranked by value per effort

### Tier 1: start now (read-only, no pipeline contact)

1. **Provision the research bucket (owner action, Cloudflare console).** `R2LabStore` and the `CFB_R2_LAB_*` variables already exist in code (`src/cks_picks_cfb/ratings_lab/artifacts.py:207-285`, `.env.example:94-106`). Everything currently lives in `~/cfb_ratings_lab_v6`, one laptop with no durability. This unblocks the holdout export and the Phase 0 data mirror.
2. **Shared research scoring module.** One tested module in `src/cks_picks_cfb/ratings_lab/` (tests in `tests/ratings_lab/`) holding what every family needs: Gaussian and integer-support CRPS, log loss with the [0.001, 0.999] clipping, Brier, recalibration slope and intercept, interval coverage, a season-week block bootstrap (2,000 resamples, seed `20260928`, shared indices across arms), paired minimum detectable effect (MDE) using the corrected `sqrt(n/N)` projection, and the negative-control permutation. Today these live inline in `run_probabilistic_probes.py`. F1–F5, G1 and the holdout need identical math, so it should exist once.
3. **Experiment ledger.** An append-only JSONL file in the lab store plus a small writer (run ID, commit, protocol hash, family, arm, cumulative look count). The protocol requires it (Phase 0) and no code exists. Every later scoring call goes through it, so build it before the first look.
4. **Forecast-parent manifest schema (the key interface).** F5 §1 defines one pregame row per `(season, week, game_id)`: cutoff, team IDs, classification, completed-game count per side, `mu` for margin and total, rolling outcome variances, mean components, fold, and code and input hashes. Write it as a versioned schema with a validator, and make every F1–F4 candidate emit it. This keeps F5 from being blocked on adapters later.

### Tier 2: next, still read-only lab work

5. **Earlier-fold V5 out-of-fold forecasts for 2016–2019 and 2021 (an F5 prerequisite).** F5 needs them and they do not exist (the replay parquet starts in 2022). The method exists: `common_bridge_predictions` (`src/cks_picks_cfb/ratings_lab/evaluation.py:285`) and `scripts/research/replay_frozen_p3.py` fit each season on strictly earlier seasons. Gaps: no total head and no calibration sigma in the committed tool. Warm-up arithmetic: 2015 has no earlier season, and 2016–2017 rest on one or two training seasons, so all three are warm-up rows. That leaves 2018, 2019 and 2021 as genuine out-of-fold seasons, exactly the three earlier seasons Amendment 10 requires before the 2022 headline fold. Output the parent manifest from item 4 and mark 2015 (and thin-history 2016–2017) as warm-up. This is training-fold material, not a 2022–2025 selection look, but it needs a small contract amendment because F5's gate says "after 12-13".
6. **Overtime and regulation-margin fact.** F5-D and the F3 joint law need verified overtime status and the regulation margin. Today these are derived ad hoc from `period >= 5`. Build one research-side fact table for 2015–2025 with period-completeness evidence, and quarantine any game whose period evidence is incomplete.
7. **Season-specific FBS/FCS membership for all ten seasons.** F5 requires classification and quarantine of unknown classes, and FCS-involved probabilities are the worst-calibrated slice measured (log loss 0.210 against 0.163 for a constant forecast). The 2015–2019 membership pull already exists (`~/cfb_ratings_lab_v6/source/cfbd-2026-11-15/`). Turn it into a pinned, hashed crosswalk.
8. **G1 matrix assembly and coverage audit, without fitting.** Build the raw and enriched feature matrices and the coverage table for 2015–2025 (the contract demands earlier-season coverage, which P5 never checked). Do not open the CFBD benchmark join. Fitting and evaluation wait for the contract gate. Learning now that some seasons lack coverage is better than learning it later.
9. **F5 construction code on fixtures only.** The F5-B scale fit, the F5-D discrete PMF (key-number weights, moving overtime mass, exponential tilt to the mean, convergence checks) and the F3 sum and difference identity checks, all tested on synthetic data. The contract's fixture list is the test plan. Nothing is scored on real 2022–2025 data until the F1–F4 freeze.

### Tier 3: genuinely waits

- Any F5 scoring on 2022–2025 (waits for the F1–F4 winner freeze, owner decision 5, 2026-11-29).
- The holdout export (12-13 close plus the bucket) and the Week 7 quote reset.
- Stage 1a safeguards and per-manifest score exceptions (they touch the weekly controller).
- Anything that changes `prepare`, the schema, Neon or the web.

## 3. Data architecture

**Keep as is:** the R2 immutable lake, hash-pinned revisions, point-in-time preparation, Neon as derived serving state, atomic releases. There is no warehouse or orchestration change, and data volume is not the constraint.

**Research side (add now, nothing in production):**

| Need | Today | Add |
|---|---|---|
| Durable lab storage | Local `~/cfb_ratings_lab_v6` only | `CFB_R2_LAB_*` bucket (Tier 1) |
| Pinned source mirror | Ad hoc local copies | Phase 0 read-only mirror of `6a-rebuild-w5-20261007-r2` with SHA-256 receipts |
| Shared forecast interface | Each family has its own parquet shape | Forecast-parent manifest schema plus validator (Tier 1) |
| Look accounting | None | Experiment ledger (Tier 1) |
| Out-of-fold history | 2022–2025 only | 2016–2019 and 2021 prequential rows (Tier 2) |
| Overtime and regulation margin | Ad hoc `period >= 5` | Verified fact table (Tier 2) |
| Classification | 2022+ via feature frame; 2015–2019 pulled once | Pinned per-season crosswalk (Tier 2) |

**A gap to accept, not fix.** Silver plays and `team_game_stats` have no per-row availability timestamp, and historical captures are recent backfills. A historical box score therefore cannot be proven available before a past cutoff. This matters only if G1 ever feeds a rating (through the F2 turnover-luck arm). Decision: label historical rows "reconstructed" (as the G1 contract already says) and use the existing six-hour availability rule (`src/cks_picks_cfb/audit/point_in_time.py:37`). Real availability proof exists going forward from 2026 capture metadata. Re-ingesting history will not create authentic timestamps, so do not spend effort on it.

**Production side (only at promotion, all additive):**

- **Win probability needs no schema change.** `predicted_spread_std_dev` is already stored per game, and `projection_resume.py:141` already computes `Phi(mu/sigma)`. Showing a pregame FBS-vs-FBS win probability is a web-only change, deferred to the summer site window. FCS-involved games stay hidden until there is an FCS sigma and an FCS mean term (owner decision 4).
- **Store distribution parameters, not distributions.** An F5-B scale is one column. An F5-D PMF is fully determined by `mu`, `sigma_B`, three key-number weights, the overtime magnitude table (season-level) and the tilt `lambda`: a few columns on the predictions row plus one small table per release. Storing PMF bins (about 100 rows per game) would add release bloat against the Neon per-branch cap (Production 750 MB, about 90 MB per release). This is a design rule.
- **Season simulation (conference title odds, win totals).** A natural extension of the existing Poisson-binomial in `season_release_team_resume`, as a new team-level projection set following the `team_resume` optional-relation pattern. This is a later feature contract, not V6 research.
- **Neon headroom.** Any new projection set adds per-release size, so the release-retention and pruning tool (offseason backlog item F) becomes a prerequisite for adding projection sets in 2027. It is not needed for research.

## 4. Recommended order

1. Owner: provision the research bucket (any day).
2. One small contract, "V6 research foundation": the scoring module, the ledger, the forecast-parent schema and validator, the overtime fact and the classification crosswalk (items 2, 3, 4, 6 and 7). Read-only, `scripts/research/` and `ratings_lab/` only, local lab output.
3. An amendment to the F5 contract allowing the earlier-fold export (item 5) before 12-13 as training-fold preparation, with no 2022–2025 scoring.
4. G1 matrix and coverage audit (item 8), then F5 fixture code (item 9).
5. After the December 13 close, carry out the holdout export and Stage 1a under their contracts. Follow the updated V6 roadmap for the structural experiments and the F5 and G1 contracts for probabilistic scoring.

## 5. Guardrails for this week

- Touch nothing in `scripts/ops/`, `scripts/pipeline/`, `src/cks_picks_cfb/season/`, `contracts/` or `web/`.
- Do not push `dev` on 2026-11-29 (the Week 13 to 14 close) or during any weekly run. Check `gh run list --workflow weekly-season-update.yml --status in_progress` first. Local `dev` is ahead of `origin/dev`, so reconcile before pushing.
- Do not open 2026 outcomes, postseason games, 2020, market data or the CFBD benchmark join in any of the above.

## 6. Verification for the foundation contract

- `uv run pytest tests/ratings_lab/` covers the new modules: CRPS of a point mass equals absolute error; Gaussian CRPS matches the closed form; the block bootstrap is deterministic under the seed; the ledger is append-only and refuses a missing protocol hash; the parent validator rejects duplicate keys, late cutoffs and unknown classifications.
- **The historical probe script stays frozen.** `scripts/research/run_probabilistic_probes.py` keeps its recorded outputs reproducible (`--check` still gives MAE 13.34 over 2,998 games). All new work uses the shared module. A parity test runs the shared module on the P1 and P6 inputs and checks that the observed means, per-game SDs, game and block standard errors and 95% block intervals match the recorded report exactly. The projected MDEs are expected to differ: the probe script scales the block SE by `sqrt(2998/2264)` (line 361) where it should use `sqrt(2264/2998)`, so the corrected projections are smaller by the factor 2264/2998 ≈ 0.755. For P6(b) that is about 0.0017 log loss (was 0.0023), 0.0006 Brier (was 0.0008) and 0.0167 CRPS (was 0.0221). The test asserts the corrected values.
- `make check` and `git diff --check`; the diff touches no files outside the research paths.
