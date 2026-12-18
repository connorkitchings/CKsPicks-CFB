# Phase D — Expected-score selection, full-lifecycle contract

- **Status:** Contract frozen 2026-12-18, before any historical fit, preflight or look. Baseline `a65c5bb2`. Look 11 is **not** declared or run by this contract's authorization.
- **Approval (this session):** write this contract; write the runner and tests; run a non-scoring historical feasibility investigation and its export if feasible; run two non-scoring preflights. **Not authorized:** declaration config, declaration commit, look 11, 2026 holdout access, push.
- **Log:** `session_logs/2026-12-18/01-phase-d-preflight.md`.
- **Parents:** [Completion program, Phase D](../2026-12-14/v6-research-completion.md#phase-d-select-and-freeze-expected-scores), [Phase C results](../2026-12-17/phase-c-power-ratings.md#results-and-decision-december-17-2026), [F3](../2026-12-14/f3-possession-team-score.md), [look 7 selection contract](../2026-12-13/expected-score-selection.md), [benchmarks](../2026-12-02/simple-benchmarks.md), [protocol](../2026-11-12/02-offseason-research-protocol.md).

## Question and scope

One declared expected-score selection round, construction C (the best eligible unrestricted football-only forecast). Phase C did not validate either rating, so unified constructions A and B are recorded as excluded. F1 had no survivor and the look 7 composite stays closed.

- **Population:** 2,998 FBS-vs-FBS games in 2022–2025, one home and one away row each. The 485 FBS-vs-FCS games are reported only. No 2020, 2026, postseason or markets.
- **Exploratory:** every headline season was examined before. Nothing here is an independent holdout.

| Id | Definition | Role |
|---|---|---|
| `v5` | Operational V5 home and away means | Comparator and fallback |
| `f3a` | Look 8 arm `a` (`runs/f3-possession-4d61a107d929/team_rows.parquet`) | Candidate |
| `blend_f3a_v5` | ½(F3-A + V5) per team | Candidate (F4) |
| `p_a` | Look 8 matched placebo for F3-A | Control |
| `blend_pa_v5` | ½(`p_a` + V5) per team | Control |
| `r0`, `r1`, `p3` (margin only) | Frozen references | Reported, never selectable |

Fitted blends are excluded. The fixed tie order is `f3a`, `blend_f3a_v5`. The candidate-to-placebo mapping is explicit: `f3a → p_a`, `blend_f3a_v5 → blend_pa_v5`. No look 7 identifier (`r1`, `blend_eq`, `p3_r1_composite`, `control`, `blend_control`, `p3_control_composite`) may be a candidate or placebo.

## Gates against V5 (all required for eligibility)

- **E1:** team-score MAE gain with a block 95% lower bound above 0.
- **E2:** no season worse than V5 by more than 0.10 on team score, margin or total.
- **E3:** no pooled regression in weeks ≤ 4 on any of the three targets.
- **E4, historical qualification:** at least three eligible earlier out-of-fold seasons for each headline season, with 2022 checked explicitly. Computed at preflight from pinned and history-stage files only.
- **Statistics:** 2,000 season-week replicates, seed `20260928`, one shared index matrix.

**Winner rule.** The lowest team-score MAE leads. A candidate whose paired interval against the leader includes zero ties with it. Ties break on margin MAE, then total MAE, then the fixed order. No eligible candidate means a V5 freeze.

**Placebo.** The winner must beat its matched placebo on team-score MAE with a lower bound above 0, otherwise the outcome is `paused_for_diagnosis` and V5 stays. Under Amendment 16 a placebo that clears the V5 gates blocks adoption.

**Family tests.** SPA and MCS over {V5, F3-A, blend}, MCS α 0.10. Reported; they decide nothing.

### Which gate governs historical qualification

The program (approved 2026-12-14) lists historical qualification in the Phase D gate table and blocks any dependent distribution claim when a historical fold is missing. Look 7 treated qualification as a separate status because its contract (2026-12-13) predates the program. The program governs here, so E4 is a gate. Under it both challengers are ineligible today (F3-A has fits only for 2022–2025), which is why feasibility of earlier folds is settled before any declaration.

## Power disclosure (proxies only)

MDE = 2.8 × SE. Never presented as measured blend power.

- **F3-A vs V5:** realized look 8 block SE 0.0636 gives MDE 0.178 (measured for F3-A itself).
- **Blend vs V5, proxy:** look 7's empirical ratio of blend to component SE, 0.0373 / 0.0697 = 0.536 (½(R1 + V5) against R1, both versus V5). Applied: SE 0.034, MDE 0.095. Sensitivity for ratios 0.45 to 0.75: SE 0.029 to 0.048, MDE 0.080 to 0.134. Assumes F3-A and R1 error correlations with V5 are similar; MAE is nonlinear.
- **Blend vs matched placebo:** same method with look 7's blend-versus-blend-control ratio.

## Status ladder

Each status is recorded separately; none implies another.

| Status | Conferred by |
|---|---|
| Statistical selection winner | Look 11 gates and winner rule |
| Historically qualified forecast parent | E4 plus a validated `forecast_parent_v1` (real variances filled after the look) |
| Phase E readiness | Qualified parent plus the finalist freeze; the F5 contract governs |
| Holdout eligibility | Phase F rules: exposure disclosure and finalist caps |
| Production adoption | A separate promotion contract only |

## Lifecycle through the Phase E handoff

1. Preflight (history stage, then two identical preflights).
2. Owner authorizes the declaration.
3. Declaration commit.
4. One registered look 11.
5. Reproduction with `report`.
6. Disposition.
7. Fill outcome variances from earlier-season residuals of the retained parent only.
8. Validate and export `forecast_parent_v1`, with outcomes in a separately keyed dataset.
9. Hand off to Phase E. If the outcome is V5, freeze V5 and export its parent the same way.

## F3-A historical-fold amendment (proposed)

F3-A's frozen fit rule trains on `TRAIN_ONLY = (2018, 2019, 2021)` plus scored seasons before S (`scripts/research/f3_possession.py`). The pinned look 8 run holds F3-A only for 2022–2025. Under the frozen rule a 2018 fold has an empty training set, so any historical fold **extends the training origin to 2015**. This is a dated amendment, not a reconstruction.

| Fold | Training seasons |
|---|---|
| 2018 | 2015–2017 |
| 2019 | 2015–2018 |
| 2021 | 2015–2019 |
| 2022–2025 | Unchanged (byte-identical to look 8) |

- **Target:** actual − R0, with R0 replayed deterministically from 2015 (the benchmarks contract runs the ridge chain from 2015 and calls 2015–2017 warm-up that produces rating states and earlier-season fits). The 2018 Elo slope was likewise fitted on 2015–2017. Replayed 2018/2019/2021 R0 forecasts must equal the pinned rows within 1e-9.
- **Formula:** k = 4, no intercept, FBS-vs-FBS training rows only, `ppp` offense and defense terms, training-set SDs.
- **Risk disclosed:** 2015 R0 forecasts begin from a cold-start level of 24 points per team, so their residuals carry team-strength signal that `ppp` may absorb and inflate early-fold coefficients. The criteria below are frozen before any fit. The training origin is never chosen on results.
- **Asymmetry disclosed:** historical folds start in 2015, headline folds in 2018.

### Materiality criteria (frozen before any fit)

Numerical validity, blocking per fold: full rank; positive training SDs; condition number < 10; at least 1,000 active training rows per `ppp` term; both `ppp` coefficients finite and positive. Coefficients of the 2022 fold are compared descriptively only.

### Outcome use in the history stage (C1)

- **Permitted:** strictly earlier training outcomes and training residuals (actual − R0) that the frozen F3-A estimator needs.
- **Prohibited before the look:** held-out candidate losses; evaluation residual summaries, including the variance of any out-of-fold forecast; candidate comparisons; outcome-based selection.
- Exported forecast rows carry no outcome column. Tests enforce the export schema and that the stage writes no loss or residual-summary keys.

### PPP verification source (C2)

The possession preflight did not measure `ppp` (F3 contract, `docs/plans/2026-12-14/f3-possession-team-score.md`). Historical `ppp` is verified against the frozen Increment 3 definition by reusing `f3_possession.values_parity` and `checkpoint_parity` (seasons 2015–2019 and 2021, checkpoints 2/4/6/8).

- **Independently verified:** per-game `ppp` values for all six historical seasons; season-to-date `ppp` at checkpoints 2/4/6/8.
- **Not independently verified:** k = 4 weights at weekly cutoffs between checkpoints. Covered only by the shared code path and tests.
- Availability parity with stage `possession-preflight-08c448d5813e` applies only to the three measurements that stage covered.

### Training-origin diagnostics (C3)

Descriptive. Thresholds are frozen here. They never change the origin, the candidates or any accuracy reading.

- **D1, coefficient magnitudes:** historical `ppp` offense and defense coefficients against the 2022–2025 fold coefficients (2.86 to 3.53).
- **D2, correction distribution:** per fold, quantiles 1/10/50/90/99 and SD of F3-A − R0 in forecast points (forecast-only quantities).
- **D3, 2015 cold-start influence:** a diagnostic-only refit of each historical fold without 2015 training rows, plus the share of 2015 rows. Never exported.
- **D4, discontinuity:** the 2021 fold (trained 2015–2019) against the 2022 fold (trained 2018/2019/2021), on coefficients and the correction distribution.
- **Material-concern flags:** any historical coefficient outside 0.5× to 2× its 2022-fold value, or of opposite sign; D3 changing any coefficient by more than 25%; a historical/2022 correction SD ratio outside 0.67 to 1.5. A flag is reported before the declaration as a blocker for owner review.

## Outcome variance estimator (C4)

Frozen now; computed only after look 11, for the retained parent only.

- **Parent rows:** only seasons with at least three earlier qualified out-of-fold seasons, which means 2022–2025.
- **Earlier folds:** 2018/2019/2021 forecasts of F3-A, the blend and V5 go into a separately keyed earlier-fold forecast dataset (means and provenance, no variance). They are residual evidence, not parent rows, so no positive-variance fallback is needed.
- **Warm-up:** R0's 2015–2017 forecasts serve only as F3-A training targets, never as residual evidence, and are documented as unavailable warm-up rows.
- **Estimator:** for a parent row in season S, `margin_outcome_variance` is the mean squared margin residual of that parent's own out-of-fold forecasts, pooled over all FBS-vs-FBS games of every qualified season before S, game-weighted, expanding window. `total_outcome_variance` is the same for total. One value per season and parent applies to both populations (disclosed). For 2022 the pool is 2018, 2019 and 2021. V5 uses the same estimator; its native `variance` stays a reported reference.
- **Eligibility:** a season with fewer than three qualified earlier seasons gets no parent rows. A parent missing any headline season is not historically qualified.
- Synthetic variances appear only in tests and in preflight readiness checks.

## Preflight failure behavior (C5)

- **Both challengers fail E4**, or the history stage hits a blocker: do not recommend look 11. Report the exact blocker. Recommend recording a V5 freeze without a look after checking V5's own qualification and parent readiness, or a separately approved remedy.
- **A material-concern flag is raised, or parent readiness is unresolved:** report the blocker and a recommended disposition before the declaration.
- **Otherwise:** finish the authorized scope and recommend whether look 11 is ready to authorize.

## Safeguards carried from look 7

`expected_score_selection.py` stays unedited (look 7's declaration pins its hash). Its `build_pairs`, `check_identities` and `placebo_check` hard-code the R1/P3 composites and index `PLACEBOS[CANDIDATES.index(winner)]`, so Phase D has its own versions. The runner reuses only generic helpers (`paired_summary`, `block_index_matrix`, `mde`, SPA, MCS, ledger, `_verified_file`, the create-once stage pattern, `forecast_parent.validate`, `verify_completed_counts`). `declare` refuses without `--authorized`; `score` refuses without a committed declaration and refuses a second look; `report` registers no look.

## Owner decisions and export conventions (dated 2026-12-18, after the first preflights, before declaration)

The owner accepted three decisions after independent review of the first preflights. They change the export convention and the declaration checks only. They change no candidate, threshold, population or scoring rule.

1. **Cutoff convention.** Exported parent rows carry `cutoff_utc` = the week's earliest kickoff minus one microsecond. The strict `forecast_parent_v1` rule `cutoff_utc < kickoff_utc` is preserved. The original model cutoff (the earliest kickoff) is preserved as `model_cutoff_utc`. `inputs_available_at` is unchanged. This is an export convention, not a change to the forecast's information set. The history stage and the preflight both verify that the original and revised cutoffs admit identical observations in every regular-season week of 2015–2019 and 2021–2025: the R0 chain's usable games and the possession feature window, including a count of observations whose availability equals the original cutoff exactly. They also verify unchanged forecast means, completed-game counts and game coverage. If any real observation changes eligibility the gate fails and nothing is adjusted.
2. **2015-origin amendment accepted**, with the disclosed coefficient (historical offense coefficients 10–16% above the 2022 fold) and correction-scale (SD 2.40–2.58 against 2.16) differences. Both sit inside the frozen bounds.
3. **FCS mean-term suppression accepted** with documented provenance (`pooled_fcs_entity_inside_the_forecast_mean`). No additive FCS term is manufactured, and the downstream FCS probability restrictions are preserved.

### Readiness gate

The preflight writes `readiness_gate.json`, which records for each check whether it **executed** and whether it **passed**. An executed diagnostic that failed is not a passed gate. `declare`, `score`, `report` and `export` verify the pinned preflight and history receipts and refuse on: a missing or not-ready gate; any history blocker; any material-concern flag; a failed or unexecuted integrity check; a history stage that differs from the config's; or stale dependencies (module hashes or import-graph list differing from disk or HEAD). E4 failing for a challenger is ineligibility, not a gate failure.

### Post-look export

After the single look and its reproduction, `export` writes the retained parent (or V5 on fallback) as `forecast_parent_v1` for 2022–2025 with outcome variances from the frozen C4 estimator, outcomes in a separately keyed dataset, a manifest and a Phase E handoff record.

## Historical feasibility

*Filled after the history stage.*

## Preflight results

*Filled after the two preflights.*
