# Phase D — Expected-score selection, full-lifecycle contract

- **Status:** Implemented 2026-12-18. Look 11 completed (commit `70b24833`). The equal blend ½(F3-A + V5) is the provisional research parent; [Amendment 16 blocks adoption](#results-and-decision-december-18-2026). Contract frozen before any historical fit, preflight or look; baseline `a65c5bb2`.
- **Approval:** first session: contract, runner, tests, non-scoring history and two preflights (no declaration, look or push). Second session: the owner accepted the cutoff, 2015-origin and FCS decisions and authorized, conditional on the corrections passing, the declaration, exactly one look (look 11), reproduction, disposition and the parent export. No holdout, production, Phase E scoring or push.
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

Second round, clean commit `2877dd05` (the corrected implementation), stage `runs/phase-d-history-2877dd058a5d`, stage SHA-256 `564503bf09b4aea8dd22d91e176d418ed345ac7c2fea9f45f7f41b1e3f03fb44`. Receipt copies: [`receipts/history-2877dd058a5d/`](receipts/history-2877dd058a5d/feasibility.json). Every first-round finding repeats: R0 replay parity 0.0, historical `ppp` parity, all three folds numerically valid, F3-A 2022–2025 bitwise equal to look 8, V5 coverage, E4 earlier-fold counts 3, 4, 5, 6, and no material-concern flag. History blockers: none. The first-round diagnostics are unchanged because the fit code is unchanged.

**Cutoff equivalence (new).** Across all 152 regular-season weeks of 2015–2019 and 2021–2025 the original and revised cutoffs admit identical observations, for both the R0 chain and the possession window: 0 mismatches, 0 missing seasons, and 0 observations whose availability equals the original cutoff exactly. The one-microsecond shift therefore changes no input.

## Preflight results

Two preflights ran on the same clean commit `2877dd05` after the history stage. Their outputs are byte-identical. Stage `runs/phase-d-preflight-2877dd058a5d/preflight.json`, stage SHA-256 `7d9574956dad0ec32f1e9e77629e56bc31fc42d53969bb607c0c6aaac1d027de`. Receipt copies: [`receipts/preflight-2877dd058a5d/`](receipts/preflight-2877dd058a5d/preflight.json). Local lab storage only (durable R2 lab storage is unprovisioned). No candidate metric was computed.

| Receipt | SHA-256 |
|---|---|
| `parity.json` | `cb5642c4d5ab72c9a52224972a481b8837972b1e064317d54aa929d0245c9369` |
| `identities.json` | `cad23e80a7d5e79dd777f4a0d81552d8f0a8533845bdbb33c86d5a71f8972506` |
| `qualification.json` | `820041f89fe13b24d3fd512bf0b387b1c7296ae82fcd32b14e3fe87973b9ca6d` |
| `parent_readiness.json` | `95f20401e5f0130b977eda3292476c8d84e9bfa36132e4136f259503ffdc3cf1` |
| `cutoff_equivalence.json` | `d8c66ef9ce29ff2eea0f82f17e9006d7302cfcc795bd3a3ba92bb0c0db53c3f4` |
| `readiness_gate.json` | `67106f214c214033792e25f939a45866ffd16743cd5d483dffa803c670fdef8a` |
| `history_stage.json` | `f2deca3b8855386fcc5c3ef7da3a701b41a8cec70c74b0625e907f01b9a2b1f5` |
| `input_hashes.json` | `ade68a265be4aefe341de5c606f6142e60c488425d959ad0c0e683d35c50f60d` |
| `power.json` | `2f458d866d46963f56e803fb9cb0867507cf9f5aef171e8bfd8ee753e57871ba` |

- `parity.json`, `identities.json`, `qualification.json` and `power.json` hash identically to the first round, so the headline forecasts, identities, E4 status and power disclosure are unchanged.
- **Parent readiness:** V5, F3-A and the blend each have 3,483 rows with **zero** `forecast_parent_v1` schema violations and zero completed-count violations (485 FCS-side counts unverifiable by design), with synthetic variances (constant 1.0, not real). Means hash, feature availability, completed-game counts and game coverage are unchanged between the original and revised cutoffs.
- **Readiness gate:** `ready: true`, no failures. All 13 entries both executed and passed.

## Results and decision (December 18, 2026)

One registered look (ledger look 11, commit `70b24833`, run `phase-d-selection-70b2483344b4`), reproduced with `report` at the same commit. All six output hashes, the look count (11) and the disposition match. Declared before scoring: commit `70b24833`, config `conf/research/offseason_2027/phase_d_selection.json`. Receipt copies: [`receipts/look-11/`](receipts/look-11/metrics.json). Exploratory: every headline season was examined before.

### Candidate scorecard (FBS-vs-FBS, 2,998 games; MAE in points; gain = V5 MAE minus candidate MAE)

| Target | V5 | R0 | F3-A | Blend | Placebo blend |
|---|---|---|---|---|---|
| Team score | 9.586 | 9.458 | 9.359 | **9.303** | 9.370 |
| Margin | 13.345 | 13.519 | 13.304 | **13.096** | n/a |
| Total | 13.490 | 12.839 | 12.870 | **12.932** | n/a |

Gain against V5 on team score: F3-A 0.227 (block 95% interval 0.096 to 0.345); blend 0.282 (0.211 to 0.345). The blend's margin gain is 0.249 (0.133 to 0.361) and its total gain 0.557 (0.432 to 0.678). F3-A's margin gain is 0.041 (−0.174 to 0.251). Frozen P3's margin MAE (12.938) is lower than the blend's (13.096) by 0.158 (interval −0.355 to 0.016, not significant) and lower than F3-A's (13.304) by 0.366 (interval −0.676 to −0.099, significant). P3 is a reference only and was never selectable.

### Gate-by-gate

| Gate | F3-A | Blend |
|---|---|---|
| E1 team-score gain, lower bound > 0 | Pass (0.096) | Pass (0.211) |
| E2 no season worse by more than 0.10 | **Fail**: margin worse by 0.121 in 2025 | Pass: every season better on all three targets |
| E3 no weeks ≤ 4 regression | **Fail**: margin +0.623, team +0.158 worse (815 games) | Pass: margin −0.205, team −0.146, total −0.323 |
| E4 three earlier folds per headline season | Pass (3, 4, 5, 6) | Pass (3, 4, 5, 6) |
| Eligible | No | **Yes** |

The winner is the blend: it is the only eligible candidate. F3-A fails E2 and E3, which confirms the early-season weakness anticipated in the design (weeks ≤ 4 team-score MAE 10.080 for F3-A against 9.922 for V5 is the known look 8 reading; the blend gives 9.776).

### Controls and uncertainty

- **Matched placebo.** The blend beats its matched placebo `blend_pa_v5` on team-score MAE by 0.0668 (block 95% interval 0.0453 to 0.0886; game-level 0.0413 to 0.0922; dyadic team-clustered 0.0347 to 0.0989). The placebo check passes, so the disposition is `provisional_parent`. The realized block SE is 0.0112, close to the 0.0107 proxy.
- **Amendment 16 blocks adoption.** The matched placebo blend `blend_pa_v5` itself clears all V5 gates (team-score gain 0.216, interval 0.145 to 0.278; E2 and E3 pass), while F3-A's own placebo `p_a` does not. By the frozen rule the placebo clearing the V5 gates rules out adoption of this parent. It remains a provisional research parent. **Erratum (2026-12-18, Phase E amendment P6):** the shuffled-possession blend retains 0.2157 / 0.2824 = 76.4% of the observed team-score gain. That indicates substantial diversification value, but it does not directly measure a pure R0/V5 blend, which was never run. The earlier wording that most of the gain comes from averaging V5 with a ridge-family forecast overstated what the placebo shows.
- **Family tests (reported, not decisive).** SPA p-value 0.0 for the best candidate (blend t = 8.19). MCS at α 0.10 retains F3-A (p 0.101) and the blend (p 1.0) and eliminates V5 (p 0.0).
- **Power.** The blend's block SE 0.0345 is the proxy's 0.034; its MDE against V5 is about 0.095, so the 0.282 gain is well above it.

### Other reported readings

- By season (blend vs V5 team MAE): 2022 9.457 vs 9.757; 2023 9.411 vs 9.733; 2024 9.303 vs 9.533; 2025 9.049 vs 9.327.
- Weeks ≤ 4 (815 games) team MAE: blend 9.776, V5 9.922, F3-A 10.080.
- FBS-vs-FCS (485 games, reported only) team MAE: blend 9.452, V5 10.219, F3-A 9.434. Negative team means: blend 1 (FBS-vs-FCS only), V5 3, none for F3-A or R0.
- Signed bias by role: home +1.02 (blend), +1.49 (V5), +0.55 (F3-A); away −0.23, +0.28, −0.73.

### Selected forecast parent and handoff

The retained parent is the **equal blend ½(F3-A + V5)**, a provisional research parent. Status ladder:

| Status | Result |
|---|---|
| Statistical selection winner | Yes (look 11) |
| Historically qualified forecast parent | Yes: E4 holds in every headline season; export validated with zero schema violations |
| Phase E readiness | Parent export complete. The F5 contract and the finalist freeze govern what follows |
| Holdout eligibility | Not decided here (Phase F rules) |
| Production adoption | **No**: Amendment 16 blocks it, and adoption needs a separate promotion contract |

The export, stage `runs/phase-d-parent-70b2483344b4` (stage SHA-256 `6cfafd183b53038fe7a2c4b6e197314525fc767b24d1bb768c9f58814fd635cf`), holds 3,483 `forecast_parent_v1` rows for 2022–2025 (854, 868, 873 and 888 by season), validated with zero violations and zero completed-count violations. Outcomes are in a separate keyed dataset and the parent rows carry none. Outcome variances come from the frozen C4 estimator over earlier qualified seasons only: margin 295.7, 293.0, 288.9 and 287.4 and total 285.1, 279.0, 276.8 and 275.2 for 2022–2025 (pools of 2,199, 2,933, 3,683 and 4,435 games). V5's native variances (about 320 to 328 for margin) are kept as a reference only.

### Remaining limitations

- Exploratory: all four headline seasons were examined before; there is no independent confirmation.
- The retained parent is a blend whose gain is mostly the V5-averaging effect (Amendment 16).
- Each variance is one value per season and parent, applied to both populations, and pools only earlier seasons, whose residuals are from forecasts made with the 2015-origin F3-A amendment.
- The FCS mean term is suppressed (pooled FCS entity inside the mean). Downstream FCS probability restrictions are preserved.
- Cutoffs are exported one microsecond before the earliest kickoff, with the model cutoff preserved; verified to admit identical inputs.
- k = 4 weights between checkpoints are not independently verified for historical seasons.
- Receipts are in local lab storage only (R2 unprovisioned); copies are committed.

### Phase E readiness recommendation

Phase E may be prepared with the blend as the frozen research parent and V5 as the operational comparator, subject to a separate owner authorization. Phase E must not describe the blend as an adopted or validated production model.

## First-round results (superseded by the second round below)

Run on clean commit `1b6a661d` as stage `runs/phase-d-history-1b6a661d4975` (stage SHA-256 `95f62d7e4f9c538c94056b8c6f6d5fa173b6272aa41de0fd998fbc392fcefddd`). Receipt copies: [`receipts/history-1b6a661d4975/`](receipts/history-1b6a661d4975/feasibility.json). Only the outcomes permitted by C1 were used. No held-out loss, residual summary or variance was computed.

| Criterion | Result |
|---|---|
| R0 replay from 2015 against pinned 2018/2019/2021 rows | Max difference 0.0 (2,542 games); the replay also equals the base rows (5,084 rows) |
| Historical `ppp` against Increment 3 | Per-game values: 20,148 rows, 28 columns, equal. Checkpoints 2/4/6/8: 6,160 rows, equal. k = 4 weights between checkpoints are not independently verified |
| Numerical validity of the 2018, 2019 and 2021 folds | All checks pass (rank, SDs, condition number < 10, at least 1,000 active rows per term, finite positive coefficients) |
| F3-A 2022–2025 under the frozen rule | Bitwise equal to look 8 (`a` column) |
| V5 coverage 2018/2019/2021 | 733, 734 and 732 FBS-vs-FBS games (2,542 in all); finite; matches the V5 file to 7e-15 |
| E4 earlier-fold counts, F3-A, V5 and blend | 3, 4, 5 and 6 for 2022–2025; 2022 checked explicitly; all eligible |
| Material-concern flags | None |

Diagnostics (descriptive): `ppp` offense coefficients 4.07, 3.87 and 3.93 (2018, 2019, 2021) against 3.51 in the 2022 fold, ratios 1.10 to 1.16. Defense coefficients 3.44, 3.34 and 3.49 against 3.46, ratios 0.97 to 1.01. Removing 2015 rows changes coefficients by −6% to −15% (2015 supplies 33%, 25% and 20% of training rows). The correction SD is 2.58, 2.46 and 2.40 points against 2.16 for 2022; the 2021/2022 ratio is 1.11. All sit inside the frozen thresholds. The offense coefficient is modestly higher in the historical folds, which is the direction the cold-start risk predicted, but it is within the frozen bounds and no origin choice was made on it.

**Recommendation:** include the earlier-fold export as a pinned Phase D input before the declaration.

### First-round preflight results

Two preflights ran on the same clean commit `1b6a661d` after the history stage. Their outputs are byte-identical. Stage `runs/phase-d-preflight-1b6a661d4975/preflight.json`, stage SHA-256 `5cafdedae4be80c72fd8b641af06bbef08bc95a7ac319a6295e91a6cf2bfa6f3`. Receipt copies: [`receipts/preflight-1b6a661d4975/`](receipts/preflight-1b6a661d4975/preflight.json). Local lab storage only; durable R2 lab storage is still unprovisioned. No candidate metric was computed.

| Receipt | SHA-256 |
|---|---|
| `parity.json` | `cb5642c4d5ab72c9a52224972a481b8837972b1e064317d54aa929d0245c9369` |
| `identities.json` | `cad23e80a7d5e79dd777f4a0d81552d8f0a8533845bdbb33c86d5a71f8972506` |
| `qualification.json` | `820041f89fe13b24d3fd512bf0b387b1c7296ae82fcd32b14e3fe87973b9ca6d` |
| `parent_readiness.json` | `f57b34d46b0d5e7293d3944296af26f6f91ff9b0d0658d381dedf9fedbf29fc9` |
| `history_stage.json` | `4316dec15692d75c53533abb7c7ffba5b2f5dcc81ed3b7650700bff3e6f90812` |
| `input_hashes.json` | `81fedad6899fc08bb87658fb6fe446c5640b9e680261b54ee601f8d8b60731dc` |
| `power.json` | `2f458d866d46963f56e803fb9cb0867507cf9f5aef171e8bfd8ee753e57871ba` |

- 3,483 games, one home and one away row each (2,998 FBS-vs-FBS, 485 FBS-vs-FCS); every input parity is 0.0; identities hold to 1.4e-14.
- E4 is eligible for F3-A and the blend (and V5). `input_hashes.json` hashes every module in the import graph.
- Power: F3-A vs V5 SE 0.0636, MDE 0.178 (measured); blend vs V5 proxy SE 0.034, MDE 0.095 (range 0.080 to 0.134); F3-A vs `p_a` SE 0.020, MDE 0.056; blend vs matched placebo proxy SE 0.0107, MDE 0.030 (ratio 0.537).

### Parent readiness: unresolved

With real means and provenance and **synthetic** variances (constant 1.0, not real), V5, F3-A and the blend each fail one rule on 81 of 3,483 rows: `cutoff_utc must be before kickoff_utc`. The ridge cutoff is the week's earliest kickoff, so the first game(s) of a week have cutoff equal to kickoff. All other checks pass: completed-game counts (0 violations, 485 FCS-side counts unverifiable by design), fold qualification, classification and population, additive components, availability before cutoff, and outcomes absent from parent rows. The FCS term is recorded as suppressed with the reason "pooled FCS entity inside the forecast mean".

A dry run of one definition validates with zero violations: `cutoff_utc` one microsecond before the week's first kickoff, with `inputs_available_at` unchanged. The model's information set is unchanged by that definition because inputs are admitted by kickoff + 6 h at or before the first kickoff. The alternative is relaxing the schema rule to `<=`. This is a schema-definition decision for the owner and is **not** adopted here.

### Decision under C5

No history blocker and no material-concern flag. Parent readiness is unresolved on the cutoff rule, so the declaration waits on an owner decision between the two definitions above. Otherwise look 11 is ready to authorize: both challengers are E4-eligible, and the declaration, look 11, reproduction, disposition and variance fill remain unrun.
