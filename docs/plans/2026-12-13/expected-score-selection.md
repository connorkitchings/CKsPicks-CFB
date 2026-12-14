# V6 Increment 5: expected-score selection

- **Status:** Implemented
- **Created:** 2026-12-13
- **Planner:** Sol
- **Approval source:** owner, 2026-12-13: approved this contract with its three selection choices (the 0.10-point per-season limit on all three targets; pooled weeks ≤ 4 non-regression on all three targets; margin MAE as the first tie-break, accepting that it can pick a worse team-score point estimate) and the placebo pause. Scope: implementation, preflight and one registered exploratory look once the checks pass. Any selected challenger stays provisional, and Increment 6 stays blocked until eligible earlier-fold forecasts exist and the finalists are frozen.
- **Implementation log:** `session_logs/2026-12-13/13-v6-expected-score-selection.md`. Planning: `session_logs/2026-12-13/12-v6-increment5-selection-planning.md`.
- **Commit policy:** Separate planning commit. Terra commits code, receipts, a dated declaration and then Results on local `dev`.

## Goal and acceptance

**Question.** Does pairing frozen forecasts produce a better eligible pair of home and away expected scores than Operational V5?

**Done when** one registered look records one outcome (provisional parent X, fallback V5, or paused for diagnosis), the parent is saved, its Increment 6 status is recorded, and the roadmap, exposure table and [plan index](../index.md) are updated.

The winner is a **provisional** parent. Nothing is adopted, served or published.

[Roadmap](../../planning/v6-roadmap.md) · [Research program](../../planning/v6-research-program.md) · [Research protocol](../2026-11-12/02-offseason-research-protocol.md) · [Increment 4 results](success-rate-ridge-comparison.md#results)

## Baseline and constraints

Inspected: local `dev` at `a105385a`, ledger at 6 looks. [Increment 4](success-rate-ridge-comparison.md#results) advanced the success-rate correction to the frozen ridge (**R1**) as an exploratory candidate. **R1 stays frozen.** Its weak 2024–2025 seasons and the missed four-game pattern are selection evidence, never tuning input.

### Candidates (frozen; nothing is fitted)

H and A are the home and away expected scores, M = H − A and T = H + A.

| Id | Pair | Role |
| --- | --- | --- |
| `v5` | `v5_home`, `v5_away` | Comparator and fallback |
| `r1` | Increment 4's saved `r1` | Candidate (F2) |
| `blend_eq` | ½(R1 + V5) per team | Candidate (F4) |
| `p3_r1_composite` | M = `p3_margin`, T = R1 total, H = (T+M)/2, A = (T−M)/2 | Candidate (F4) |
| `r0`, `p3` | Increment 4's saved `r0`; `p3_margin` | References only |

All three candidates claim **team-score MAE**, the one target that is new for each.

### Limits on the composite's claims

- Exact per-game tests: composite margin equals `p3_margin`, and composite total equals the R1 total (tolerance 1e-9).
- It makes no new margin or total claim. Its margin result is P3's and its total result is R1's, both already known from Increment 4's look and disclosed as such.
- P3 is compared on margin only. For the composite that comparison is an identity.
- No clipping. Negative team means are counted and reported.
- It is **not** a 2026 finalist: P3's 2026 Weeks 0–6 were already scored, and [Amendment 14](../2026-11-12/02-offseason-research-protocol.md) as applied excludes P3. The registered 2027 P3 test (`conf/research/offseason_2027/protocol.yaml`, `frozen_candidates`: stages 0–3, margin only) is evidence about the composite's margin component only. Confirming its team scores or totals in 2027 needs its own frozen criteria.

### Deferred

F1 estimators, F3 possession forecasts, further F2 arms, a fitted F4 weight (R1 has no out-of-fold rows before 2022) and F5.

### Population, exposure and pinned inputs

- FBS-vs-FBS, 2022–2025, 2,998 games, both team rows of a game. FBS-vs-FCS is reported and does not gate.
- Excluded: 2020, postseason, markets and every 2026 row.
- All four seasons were already examined, so the result is **exploratory**. It is not independent confirmation.
- The look reads only pinned files from `CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6`, each verified by SHA-256 before opening:

| Input | Pin |
| --- | --- |
| `team_rows.parquet` of run `success-rate-ridge-ff40b1ab17d0` (R0, R1, control, V5, `p3_margin`, actual) | `a2d1cdeb…` |
| Increment 2 headline predictions | `82313a93…` |
| Frozen P3 predictions, `source/model-head-start-evidence/p3/predictions.parquet` | `4a60ff04…` |

Earlier-fold files are read for availability only.

### Eligibility

Season/week block bootstrap: 2,000 replicates, seed `20260928`, one index matrix shared by every arm. Gates are all against V5:

| Gate | Rule | Source |
| --- | --- | --- |
| **E1** | Team-score MAE gain with block 95% interval above zero | Protocol adoption rule, applied to the claimed target |
| **E2** | No season's team-score, margin or total MAE more than 0.10 worse | **Proposed selection choice** |
| **E3** | On weeks ≤ 4 (the data has no week 0), none of the three worse on the point estimate | **Proposed selection choice** |

The protocol states the season and early-week limits for adoption. Applying them to all three targets at selection is this contract's proposal. Interval coverage gates belong to Increment 6.

### Winner rule

Among eligible candidates:

1. The leader has the lowest team-score MAE.
2. Candidates whose block 95% interval against the leader includes zero are tied with it.
3. Among the tied, take the lowest margin MAE, then the lowest total MAE.
4. If still equal within 1e-9, take the first in the fixed order `r1`, `blend_eq`, composite.
5. If none is eligible, the outcome is the V5 fallback.

**Tradeoff to accept or change at approval:** an interval containing zero means the comparison did not resolve a team-score difference; it is not evidence of equality. An imprecisely estimated candidate can therefore win on margin despite a worse team-score point estimate. The composite, which carries P3's margin, is the likely beneficiary.

### Negative control for this family

**What it detects:** a selection win that does not need the success-rate information. A shuffled-feature arm still carries the ridge's baseline skill, which already beats V5 on some targets.

**Arms:** Increment 4's saved `control` forecasts substituted for R1: `control`, ½(control + V5), and the composite built from P3's margin and the control total. Nothing is fitted.

**Passage:** the placebo set goes through the same gates and winner rule against V5, separately from the real set. Every placebo gate result and the placebo "winner" are reported.

**Pause rule:** the real winner W must beat its own placebo counterpart on team-score MAE with the block 95% interval above zero. Otherwise the outcome is **paused for diagnosis** from the saved outputs, and V5 stays in place until a dated owner decision. A V5 fallback needs no test.

**What a pause says:** if the winner fails this test, record **paused for diagnosis**, keep V5, and report that the look did not establish an incremental benefit from success-rate information. That is all the test can say.

**[Amendment 16](../2026-11-12/02-offseason-research-protocol.md) still applies unchanged:** if any placebo clears the V5 gates, the result cannot support adoption. It can only name a provisional research parent. The pause rule adds a requirement and loosens none.

**Limits:**

- There is one shuffle realization.
- The control cannot test P3's margin.
- R1 against control is nearly known from Increment 4. The blend and composite comparisons are new.
- **A composite win would probably pause.** Per game, mean team-score error is max(|total error|, |margin error|) / 2, and the composite differs from its placebo only in the total. Increment 4 found R1's totals slightly worse than R0's (MAE gain −0.088, block 95% −0.189 to +0.012), and the control is close to R0. The composite is therefore unlikely to beat its placebo on team-score MAE. That would be a correct reading of the rule: its advantage over V5 would not depend on success rate.

### Declared locus and power

Diagnostic only, fixed before the look. Minimum detectable effect (MDE) is 2.8 × block standard error (SE).

| Arm | Expected location of team-score gain | Proxy SE vs V5 → MDE | Proxy SE vs placebo → MDE |
| --- | --- | --- | --- |
| `r1` | Home-team rows (V5 home bias +1.49, R1 +0.53) | 0.0697 → 0.195 (Increment 4, realized) | 0.0202 → 0.057 (Increment 4, R1 vs R0) |
| `blend_eq` | Games where V5 and R1 disagree most | 0.035 → 0.098 (half of R1's; assumption) | 0.010 → 0.028 (same assumption) |
| composite | Weeks ≤ 4 and cross-tier games (P3's documented gain) | 0.0697 → 0.195 (borrowed; unmeasured) | 0.0202 → 0.057 (borrowed; unmeasured) |

### Family tests: SPA and MCS

The protocol requires both. No code exists and `arch` is not installed.

- New module `src/cks_picks_cfb/ratings_lab/multiple_comparisons.py` on the shared block indices: Hansen's superior predictive ability test (SPA, consistent p-value; null: no candidate beats V5 on team score) and the model confidence set (MCS, Tmax, α = 0.10) over {V5, R1, blend, composite}.
- Zero variance: identical losses give statistic 0. In MCS a constant nonzero difference eliminates the worse arm. In SPA (one-sided, gain = V5 loss − candidate loss) a constant positive gain rejects, and a constant negative gain cannot reject by itself.
- Tests: reference values generated once from a pinned `arch` version (`uv run --with arch==<version>`) in the one-observation-per-block case, stored as fixtures with the generating script and matched within a stated Monte Carlo tolerance; plus hand-computed zero-variance and dominance cases.
- These are reported. They do not change the winner rule.

**Fixed at implementation, before the declaration:**

- Reference values: `arch==8.0.0` (numpy 2.2.6), circular bootstrap with `block_size=1` (the iid bootstrap), 40,000 replicates, seed 20261213, SPA `studentize=True, nested=True`, MCS `method="max", size=0.10`, 120 observations from data seed 5. P-values match within 0.015 absolute, four Monte Carlo standard errors of the difference between two estimates at p = 0.5. Script and inputs: `tests/ratings_lab/fixtures/multiple_comparisons/`.
- That `arch` version compares unstudentized gains in SPA, so the SPA reference cases have equal-variance arms. Studentization with unequal variances and unequal block sizes is checked by hand-computed tests.
- SPA's consistent-recentering threshold √(2 log log n) takes n as the number of season/week blocks.
- The sentence that a constant nonzero difference eliminates the worse arm is exact for a two-arm set. With more arms, Tmax tests each against the set average, so a very noisy third arm can keep a constantly worse arm in the set. The worse arm of such a pair is still never removed after the better one.
- Prior-game bands assign a game the smaller of its two teams' `prior_games`, so these band results are not comparable row for row with Increment 4's team-row bands.

### Selection output and Increment 6 qualification

The look saves an immutable `provisional_parent.parquet` (season, week, game_id, teams, population, H, A, margin, total) with the candidate id, formula, source SHA-256s, stage hash and control outcome.

Qualification is a separate recorded status, `blocked` or `eligible`:

- Preflight records, per component, which of 2015–2019, 2021 and 2022–2025 have out-of-fold rows in pinned files. Nothing is manufactured.
- [F5](../2026-11-29/f5-predictive-distributions.md#1-establish-the-parent-and-folds) needs at least three eligible earlier seasons for each headline season, with 2022 checked explicitly.
- **All three candidates contain R1, which has no out-of-fold rows before 2022, so any candidate that wins is `blocked`** until a separately approved earlier-fold export.
- F5 also waits for the finalist freeze, which follows the last declared round.

**Later F1/F3 rounds:** the incumbent competes as a candidate with each new entrant, on the same game keys, under this same frozen rule, in a new declared look. An entrant missing keys is compared on the intersection, which is disclosed, and cannot replace the incumbent.

### Evidence spent

- One look: family `v6_expected_score_selection`, protocol `offseason_2027_v1`.
- 2026 stays reserved: at most 3 finalists per target, with a Holm correction. `r1` and `blend_eq` are eligible; the composite is not.

### Reported, not deciding

Each candidate against V5 and R0 on all three targets (P3 on margin only); results by season, weeks ≤ 4 and prior-game band; signed bias by role; total-error cancellation; game-level and team-clustered intervals; FBS-vs-FCS.

## Ordered changes

**Terra write set:** `scripts/research/expected_score_selection.py`, `src/cks_picks_cfb/ratings_lab/multiple_comparisons.py`, `tests/ratings_lab/test_expected_score_selection.py`, `tests/ratings_lab/test_multiple_comparisons.py` and its fixtures, and `conf/research/offseason_2027/expected_score_selection.json`, plus the post-scoring documents below. Nothing under `web/`, `contracts/` or `scripts/pipeline/`.

Reuse `game_table`, `_losses` and the `run` resume pattern from `scripts/research/success_rate_ridge.py` without editing it; `paired_summary`, `block_index_matrix` and `mde` from `ratings_lab/scoring.py`; and `_verified_file`.

1. **SPA and MCS module** with its reference and zero-variance tests.
2. **Runner** (candidates, placebo set, gates, winner rule, parent output, qualification status) with its tests.
3. **Preflight, no candidate scored:** verify pins, key parity across inputs, coherence and composite identities, earlier-fold availability, and input and code hashes. Then a dated **declaration commit** pinning inputs, module SHA-256s, seeds, gates and the preflight stage.
4. **One registered scoring look** from a clean tree. The runner reads the ledger position from the verified chain. Outputs are create-once with their SHA-256s in the stage manifest; a report-only command recomputes from them and registers no look; a second scoring look for the same declaration is refused.
5. **Post-scoring checkpoint** ([template](../../planning/v6-checkpoints.md)): Results in this contract, the roadmap's Increment 5 row, an exposure-table row and the plan index.

## Validation

Required tests:

- coherence (H − A = M, H + A = T) and both composite identities
- each gate at its boundary
- the winner rule: a tie, the final tie-break and the V5 fallback
- the placebo pause in both directions
- the season guard refuses 2020 and 2026
- a second look is refused, and report-only registers none
- SPA and MCS cases, including zero variance
- SPA with constant positive, constant negative and identical losses; these must pass before the declaration commit
- qualification status

Then `make check`, `git diff --check` and `uv run mkdocs build --strict`. A deterministic preflight rerun yields identical hashes.

**Stop gates:**

- Any change to a formula, claim, gate, winner rule or control returns to Sol.
- A parity or coherence failure means no look is registered.
- Out of scope: the `forecast_parent_v1` export and any earlier-fold export.

## Handoff/amendments

- **Approval gate:** met on 2026-12-13 (see the approval source above).
- **Independent work:** the [holdout export amendment](../2026-11-12/05-holdout-replay-readiness.md) and the [F3 preflight](possession-team-score-preflight.md) have their own approvals and do not gate this contract.
- **Amendments:** 2026-12-13, at approval: the SPA zero-variance sentence was corrected to match a one-sided test. Before the declaration the owner also required: all 3,483 headline game keys with exactly one home and one away row each (2,998 FBS-vs-FBS select, 485 FBS-vs-FCS are reported); a saved parent that agrees with the placebo outcome (a paused outcome saves V5); and reference fixtures that record the `arch` version and settings and check the game-weighted block means with unequal block sizes. No gate, formula, winner rule or control changed.

## Results

**Outcome: paused for diagnosis. V5 is retained.** The winner rule chose the P3-margin/R1-total composite, and it did not beat its own placebo. The look did not establish an incremental benefit from success-rate information. Exploratory; nothing is adopted, served or published.

### Run identity

| Item | Value |
| --- | --- |
| Preflight | stage `expected-score-selection-preflight-973f133f220f` (`3cfd1b99…`), identical on rerun |
| Code and declaration commits | `973f133f`, `de412658` |
| Run | `expected-score-selection-de4126589ae4`, ledger look 7 (the family's only look) |
| Saved parent | `provisional_parent.parquet` (`129698f6…`): V5 means, `candidate_id = v5`, `outcome = paused_for_diagnosis`, 3,483 games |
| Other outputs | `pairs.parquet` `4468a817…`, `provisional_parent.json` `48ad5b4b…`, `metrics.json` `f639759a…`, `scoring.json` `7b41472e…` |
| Reproduction | `report` returned byte-identical output and registered no look |

Preflight parity was exact (maximum difference 0.0) on all 3,483 keys: 2,998 FBS-vs-FBS and 485 FBS-vs-FCS. Composite identities held within 1.5e-14.

### Candidates against V5 (2,998 FBS-vs-FBS games)

MAE in points. Gain is V5 minus candidate, so positive favors the candidate.

| Arm | Team-score MAE | Margin MAE | Total MAE | Team-score gain, block 95% | E1 | E2 | E3 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `v5` | 9.586 | 13.345 | 13.490 | — | — | — | — |
| `r1` | 9.401 | 13.294 | 12.927 | +0.185 (+0.042 to +0.316) | pass | **fail** | **fail** |
| `blend_eq` | 9.339 | 13.066 | 13.022 | +0.247 (+0.174 to +0.317) | pass | pass | pass |
| `p3_r1_composite` | 9.218 | 12.938 | 12.927 | +0.367 (+0.267 to +0.472) | pass | pass | pass |

- `r1` failed E2 on 2025 margin (0.242 worse) and E3 on weeks ≤ 4 (margin 0.465 and team score 0.166 worse).
- The composite led on team-score MAE and no other eligible candidate tied it, so the margin tie-break never applied.

### Negative control

| Placebo | Team-score gain vs V5, block 95% | Passes all V5 gates |
| --- | --- | --- |
| `control` | +0.125 (−0.005 to +0.243) | no |
| `blend_control` | +0.215 (+0.144 to +0.277) | **yes** |
| `p3_control_composite` (placebo winner) | +0.396 (+0.320 to +0.480) | **yes** |

**Pause test:** composite against `p3_control_composite`, team-score gain −0.029 (block 95% −0.070 to +0.009; minimum detectable effect 0.057). The lower bound is not above zero, so the rule pauses. Amendment 16 also applies: two placebos cleared the V5 gates, so this look cannot support adoption. The contract had predicted that a composite win would probably pause.

### Family tests (reported, not deciding)

- **SPA:** consistent, lower and upper p-values all 0.0 (no bootstrap maximum reached the statistic, 7.13). It rejects the null that no candidate beats V5 on team score.
- **MCS (α = 0.10):** only the composite is included. V5 (p = 0.000), `r1` and `blend_eq` (both p = 0.017) are eliminated.

Neither test involves the placebos, so neither bears on the pause.

### Other reported results

| Slice (team-score MAE) | `v5` | `r0` | `r1` | `blend_eq` | composite |
| --- | --- | --- | --- | --- | --- |
| 2022 | 9.757 | 9.594 | 9.474 | 9.478 | 9.223 |
| 2023 | 9.733 | 9.509 | 9.434 | 9.437 | 9.299 |
| 2024 | 9.533 | 9.443 | 9.444 | 9.346 | 9.319 |
| 2025 | 9.326 | 9.290 | 9.255 | 9.102 | 9.034 |
| Weeks ≤ 4 (815 games) | 9.922 | 10.178 | 10.088 | 9.771 | 9.367 |
| FBS-vs-FCS (485 games) | 10.219 | 9.422 | 9.364 | 9.431 | 9.316 |

- Signed bias (home, away): V5 +1.49, +0.28; `r1` +0.53, −0.66; `blend_eq` +1.01, −0.19; composite −0.09, −0.04.
- Against frozen P3 on margin: `r1` is worse (gain −0.356, block 95% −0.677 to −0.090); `blend_eq` is not resolved (−0.128, −0.337 to +0.051); the composite equals it by construction.
- Negative team means, not clipped: composite 1 FBS-vs-FBS and 18 FBS-vs-FCS; its placebo 1 and 20; V5 3 FBS-vs-FCS.
- Scoring printed NumPy floating-point warnings from the team-clustered standard error. An explicit-sum recomputation of the pause comparison's clustered standard error matched it (0.01768).

### Increment 6 qualification

The retained parent V5 is **eligible** on fold count (3, 4, 5 and 6 earlier seasons for 2022–2025). The paused composite is `blocked`, as is any arm containing R1 (no earlier folds for 2022). F5 still waits for the finalist freeze, and this pause does not freeze anything.

### Owner decision, 2026-12-13

**Retain V5. The diagnosis is concluded.** The recorded outcome stays **paused for diagnosis, V5 retained**. No new look follows, and the runner-up does not move into the parent slot.

Reasons:

- Over V5, the composite (P3 margin, R1 total) gained +0.367 on team score. The same margin paired with the shuffled-control total gained +0.396. Head to head, the real composite was −0.029 (block 95% −0.070 to +0.009). The pairing did well on these games, but nothing credits success-rate information for it.
- Look 6's narrower finding stands: under that experiment's declared rule, the correction improved plain ridge.
- The deciding season/week block interval is a separate calculation from the team-clustered sensitivity that printed the warnings. The matched recalculation supports that sensitivity result only.
