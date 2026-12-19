# Phase E — Predictive distributions on the Phase D research parent

- **Status:** **Implemented 2026-12-19, ledger look 12.** Contract frozen 2026-12-18 before any Phase E code, fit or look. The owner authorized the full run on 2026-12-19. Declaration commit `c427fa51`, one scoring look, report reproduced every output hash, finalist export written. **Finalist: B** (the F5-B variable-scale Gaussian); A and D do not advance; E is deferred. **`parent_adoption_status: blocked_by_amendment_16` — the result confers no operational adoption, no holdout eligibility and no production readiness.** Results are in [Look 12 results](#look-12-results). Frozen thresholds were not changed.
- **Approval:** On 2026-12-18 the owner approved the Phase E revision 2 design and amendments P1–P8, subject to four final corrections (control dependency, power calculations, exact scoring conventions and multiplicity, preserved scope). They are incorporated below. Each amendment is dated 2026-12-18. Amendment P9 (fixed Holm family) was added the same day before any look; it is a tightening that loosens nothing.
- **Parents:** [F5 contract](../2026-11-29/f5-predictive-distributions.md), [completion program, Phase E](../2026-12-14/v6-research-completion.md#phase-e-evaluate-predictive-distributions), [Phase D results](phase-d-expected-score-selection.md#results-and-decision-december-18-2026), [protocol](../2026-11-12/02-offseason-research-protocol.md) (Amendments 10, 12, 16, 18), [probabilistic research](../../research/probabilistic-modeling-2026-11.md).
- **Log:** `session_logs/2026-12-18/02-phase-e-preflight.md`, `session_logs/2026-12-18/03-phase-e-rehearsal.md`, `session_logs/2026-12-19/02-phase-e-look12.md`.

## Questions

**Q1.** Does the complete system (the frozen blend mean plus a probability model) improve on Operational V5's stored-sigma forecast? **Q2.** Do the probability models B and D genuinely improve on the simple frozen-mean Gaussian baseline A? Every arm shares the blend's mean, so Q1 can be answered "yes" by the mean alone. Q2 has its own rules, controls and power statement. Exploratory: every headline season was examined before.

## Scope and parent

- **Population:** 2,998 FBS-vs-FBS regular-season games, 2022–2025 (all four seasons score because Phase D supplies three earlier seasons for 2022). FBS-vs-FCS (485) is reported only. No 2020, 2026, postseason or markets.
- **Parent (P1):** "adopted" in F5's entry gate means "frozen by the Phase D disposition for development evaluation". The parent is `blend_f3a_v5`, stage `phase-d-parent-70b2483344b4`. Selection confers no operational adoption, holdout eligibility or production readiness. Every Phase E artifact carries `parent_adoption_status: blocked_by_amendment_16`. V5 remains the protocol comparator.
- **Frozen:** Phase D means and variances; no change to registered V5 thresholds; no posterior or rating variance added; no FCS mean term manufactured; no observed overtime information in any forecast; no 2026 access; no production change; one future scoring look (ledger look 12, family `v6_phase_e_predictive_distributions`).

## Arms and exact scoring conventions (P4)

| Arm | Definition |
|---|---|
| `v5` | Operational V5 stored-sigma Gaussian (comparator) |
| `A` | Parent mean, constant earlier-season sigma `sqrt(outcome variance)` (simple frozen-mean benchmark) |
| `B` | Parent mean, F5-B scale (`log sigma = b0 + b1/(1+g) + b2*log(1+abs(mu)/7)`, slopes ≥ 0) |
| `D` | F5-D PMF built on B's scale (key weights at 0, ±3, ±7; regulation label; OT transfer; tilt to `mu`) |
| `E` | Deferred (no cutoff-valid joint draws or calibrated `u_i` for the blend; V5 supplies component variances only; no cross-model dependence) |
| `R` | F5-R recalibration reference, reported, never a finalist |
| `B_perm`, `D_perm` | Registered shuffled-input controls: within-season permutation of the shape inputs with the seeded RNG, each game's mean preserved, discrete PMFs re-centred |
| `D_plc` | Shape placebo: D's mechanics, penalty and fit, with the key weights at `{0, ±5, ±9}` in place of `{0, ±3, ±7}` (the zero weight is structural to the OT mechanism and is kept) |
| `D_noKey` | Ablation: D with the ±3 and ±7 weights fixed at 1 (zero weight, OT transfer and tilt kept) |
| `A_unitbin`, `B_unitbin` | Rounded Gaussians (unit bins on the same support) for common-basis comparisons; no new parameters |

**Conventions (frozen).**
- A vs V5, B vs V5 and B vs A use analytic continuous Gaussian CRPS.
- D vs V5 uses the registered comparison: D's integer-support CRPS against V5's analytic Gaussian CRPS.
- D vs `B_unitbin` and D vs `A_unitbin` use common integer-support CRPS (`sum_k (F(k) - 1[y <= k])²` on identical support, orientation home minus away).
- Rounded-Gaussian sensitivities (V5, A, B on the unit-bin basis) are reported for every comparison. A synthetic, outcome-free convention-offset study quantifies the offset between analytic continuous and integer-support CRPS before declaration.
- Home win probability `P(M > 0)`; equal-tail 5th/95th percentiles; log loss, Brier, logistic recalibration slope, coverage and width on the same rows.

## Registered V5 gates (unchanged, per arm; answers Q1)

CRPS gain against V5 stored sigma: two-sided 95% season-week block interval lower bound > 0 and mean gain ≥ **0.025**; recalibration slope 0.85–1.15; 90% coverage 0.87–0.93; margin and total MAE non-regression, early-week and by-season checks; log-loss floor 0.0025 and Brier reported as context; game-level and team-clustered sensitivities. Statistics: 2,000 shared season-week block resamples, seed `20260928`, one index matrix, whole-block game-weighted means.

## Incremental rules (answers Q2)

All gains are simpler-arm CRPS minus complex-arm CRPS on identical rows. Let `LB(x)` denote the lower endpoint of the two-sided 95% block interval and `p(x)` the two-sided bootstrap p-value defined below.

**B advances only if** B is V5-eligible, `LB(B > A) > 0`, and `LB(B > B_perm) > 0`.
**D advances only if** D is V5-eligible (registered comparison), `LB(D > A_unitbin) > 0`, `LB(D > B_unitbin) > 0`, and `LB(D > D_plc) > 0`.
**A advances only on its own V5 gates.**

### Scale-control rule for D (frozen before implementation)

The scale permutation `D_perm` tests only the contribution of **variable uncertainty**. It is not a requirement for D's shape claim. If B's fitted slopes are zero, `sigma_B` is constant and `D_perm` equals D exactly, so a requirement to beat it would be impossible. D's independent shape value is established by `D_plc`, the ablation chain and the two incremental comparisons, none of which depends on a variable scale.

Mathematically, for the scored rows of a season set let `cv = sd(sigma_B) / mean(sigma_B)` over pregame scale values, using only fitted parameters and pregame covariates. The scale control is **non-discriminating** when `cv < tau` with `tau = 0.03`. Rationale: the second-order expected CRPS penalty of mis-assigning a scale is about `CRPS × cv² ≈ 9.3 × cv²`; at `cv = 0.03` that is 0.0084, half the control comparison's minimum detectable effect (about 0.017), so below it the control cannot be told from D. Consequences, frozen now:
- `B_perm` is required for B (B has no claim without variable uncertainty; when non-discriminating B ≈ A and `B > A` cannot hold).
- `D_perm` is run and reported for D, with its literal Amendment 16 consequence (below). It never enters D's advancement. The label follows `predictive_distributions.scale_control_status`: `cv = 0` (constant scale) means the permuted scale is identical to the original and `D_perm` equals D ("not applicable"); `0 < cv < tau` is a **non-discriminating control**: the permuted forecast differs from D (it is not an identical forecast) but the control cannot be told apart from D; `cv >= tau` is discriminating.
- Attribution chain `B_unitbin → D_noKey → D` is reported (zero/no-tie handling versus key-number weights) and is not a gate.

Tests must cover constant-scale (`cv = 0`), near-constant-scale (`cv = 0.02` below and `cv = 0.04` above tau) and genuinely variable-scale (`cv ≈ 0.15`) scenarios.

### Literal Amendment 16

Each registered shuffled-input control (`B_perm`, `D_perm`) also runs through the registered V5 gates. A control that clears them is recorded as an adoption restriction on that result (expected, through the shared mean). It does not alter advancement.

## Bootstrap p-values, intersection claims and Holm (frozen)

- **Statistic:** `G` = whole-block game-weighted mean gain. Replicates `G*_b`, `b = 1..2000`, from the shared index matrix.
- **Null centering:** `Z*_b = G*_b - G` (the bootstrap distribution centred at the observed gain, representing H0: gain = 0).
- **Tail and correction:** one-sided in the claimed direction, with the add-one correction: `p1 = (1 + #{b: Z*_b >= G}) / 2001` when `G > 0`, else `p1 = 1`. Two-sided `p = min(1, 2 * p1)`. Minimum attainable `p` = 0.001.
- **Arm claims:** `p_B = p(B > A)`. For D's **intersection claim** `p_D = max(p(D > A_unitbin), p(D > B_unitbin))`, the maximum component p-value.
- **Holm (alpha = 0.05) across the fixed family {B, D} (P9):** order `p_(1) <= p_(2)`; adjusted `p_adj(1) = min(1, 2 p_(1))`, `p_adj(2) = min(1, max(p_adj(1), p_(2)))`. An arm passes the multiplicity guard when its `p_adj < 0.05`. **The family is always {B, D}, whatever each arm's V5 eligibility.** V5 eligibility is a separate conjunctive gate in the decision table, not a family-membership test. The earlier frozen rule, under which a V5-ineligible arm left the family and Holm ran over the remainder, is retained only as a reported sensitivity ("dropped rule"; `decide(..., holm_family="dropped")`, the `*_dropped` simulation columns and `null_fwer_comparison`) and decides nothing. P9 is a tightening: with a fixed family of two, every adjusted p-value is at least as large as under the dropped rule, so no arm that failed before can pass now. The family and its p-values are unchanged by any integrity failure (below); only the invalidated claim's disposition changes.
- **Controls enter as conjunctive gates, not as p-value components:** `LB(B > B_perm) > 0` for B and `LB(D > D_plc) > 0` for D are additional hurdles evaluated at the unadjusted 95% interval. A conjunction of further gates can only reduce false advancement, so no extra adjustment is needed.
- Holm across the three V5 claims (A, B, D) is reported as a sensitivity and decides nothing.

### Advancement decision table (frozen)

Let `S_x` be V5 eligibility, `I_B = LB(B>A)>0 and LB(B>B_perm)>0`, `I_Dn = LB(D>A_unitbin)>0`, `I_Db = LB(D>B_unitbin)>0`, `C_D = LB(D>D_plc)>0`, `H_x` the Holm pass over the fixed family {B, D} (P9). Eligibility `S_x` is a separate conjunct and never changes the family.
1. B advances iff `S_B ∧ I_B ∧ H_B`. 
2. D advances iff `S_D ∧ I_Dn ∧ I_Db ∧ C_D ∧ H_D`.
3. A enters the finalist pool on its own V5 gates (`S_A`). A is the simple benchmark and ranks like any other arm.
4. **An unresolved D vs B comparison (`I_Db` false) means insufficient evidence of additional shape improvement. It does not establish that D's improvement comes from B.** D then does not advance as a shape arm; it is reported.
5. B and D enter the pool only when eligibility, the incremental requirements and the Holm pass all hold. If B fails and D passes, the pool is {A, D} when A qualifies and {D} otherwise.
6. A complex arm that beats V5 but fails its incremental requirements does not advance, however large its gain against V5.
7. Finalists: the pool above (A on its own gates; B and D only as in item 5; E deferred), ranked by registered CRPS gain against V5 (D by its registered comparison). Exact ties (gains equal within 1e-9) break in the order **A, B, D, E**. At most two finalists in total; slots are not filled to reach the cap. If the pool is empty there is no finalist and V5 stands (see the no-finalist disposition below).
Practical magnitude (CRPS points, percent of A's CRPS, log-loss and Brier equivalents, share of games where arms differ, position relative to the MDE and to the 0.025 reference) is reported separately and gates nothing. Tests enumerate every combination of V5 eligibility, incremental results, control results and Holm outcomes against an independent truth table.

## Scoring-time checks, integrity propagation and disposition

- **Scoring-time convergence.** Forecasts are frozen before any outcome is joined. After the join, every frozen PMF arm (`A_unitbin`, `B_unitbin`, `V5_unitbin`, `D`, `D_plc`, `D_noKey`, `D_perm`) is checked per game by `predictive_distributions.scoring_convergence`: the PMF is rebuilt at twice the frozen half-width (at least twice |y|) and its integer-support CRPS at the observed margin must move by no more than the in-forecast convergence tolerance (`CONVERGENCE_TOL = 1e-8`, reused, no new threshold). A failure is recorded as an `integrity_failure` for that arm; **the forecast is never rebuilt** and the original CRPS is the one scored.
- **Integrity propagation.** Each advancement claim declares the arms it depends on, plus the shared inputs `V5` and `outcomes`: A depends on `V5` and `A`; B on `V5`, `B`, `A` and `B_perm`; D on `V5`, `D`, `A_unitbin`, `B_unitbin` and `D_plc`. `D_perm`, `D_noKey` and `V5_unitbin` are reported-only and block nothing. A failure of any required arm (including non-finite scores) invalidates every claim that depends on it and that claim does not advance; a failure of `V5` or of the outcomes (non-finite or non-integer margins, invalid V5 stored forecast) blocks every disposition. The registered look and all evidence are preserved: no retry, no substitution, no rebuilt forecast, and the Holm family and p-values are not altered.
- **No-finalist disposition.** When no arm advances, `export` writes a `disposition` stage (`V5 stands`) carrying the same parent, power declaration, exposure statement and `parent_adoption_status` as a finalist export, plus the per-arm decisions and any integrity failures; it does not raise.
- **Reported diagnostics (decide nothing).** SPA (V5 benchmark against A, B, D, each on its registered loss) and MCS (over {V5, A, B, D}, alpha 0.10) on the shared season-week block index, for CRPS (primary) and win log loss (Amendment 18); paired-summary fields (SD, game and block SE, observed and projected MDE) for CRPS, log loss and Brier on every registered comparison; completed-game stages (0-2, 3, 4+), predicted-gap quartiles with boundaries computed from strictly earlier seasons only, season and early-week slices, reliability and interval diagnostics, observed against predicted signed +-3 and +-7 and within-3 frequencies, FBS-FCS point MAE (probabilities suppressed), the dropped-rule sensitivity and the synthetic `null_fwer_comparison`.
- **Runtime.** Wall-clock time is written only to a separate `runtime.json` next to the scoring stage, never into a scientific output or receipt. `score` refuses a second completed scoring; `report` registers nothing, recomputes in memory and refuses unless every output hash equals the registered one. Scientific outputs carry no timestamp or duration and are byte-identical between repeated runs.
- **Environment.** Every runner command takes an explicit `Environment` (storage, config path, commit, `git show`, protocol reader, context loader, V5 frame loader); only the command line builds the production wiring (`Environment.real()`), so a rehearsal on earlier-season rows injects its own.

## Power and Amendment 12 (programmatic; proxies, no new candidate outcomes)

**Terms.** Expected gain E; registered floor (0.025 CRPS, 0.0025 log loss); paired block SE; MDE = 2.8016 × SE; single-comparison clearance `P1 = Φ((E − max(1.96·SE, floor)) / SE)` for the V5 CRPS rule; and the **complete advancement probability** (all V5 gates, incremental lower bounds, controls and Holm), which depends on unknown joint behaviour. **Amendment 12:** a registered floor below the measured MDE makes that claim exploratory.

- Corrected single-comparison values (E = 0.10): SE 0.029 → 0.932; SE 0.037 → 0.771; SE 0.046 → 0.585. At E = 0.19 all three exceed 0.98. Power tables are generated by `predictive_distributions.power_table()` and pinned by regression tests.
- The projected A vs V5 gain of about 0.19 rests on Gaussian-shape assumptions listed in the power receipt; sensitivity range 0.10–0.26 (Gaussian, t8, t5). MAE and sigma alone do not identify expected CRPS.
- SE proxies are projected once from observed pilot intervals (n = 2,264 to 2,998 by `sqrt(2264/2998)`); the blend-versus-V5 proxy uses Phase D's margin-MAE SE (already at n = 2,998) times the pilot block-SE ratios (CRPS 0.639, log loss 0.040, Brier 0.0172). Earlier erratum-corrected MDEs are not rescaled again.
- **Bounded synthetic advancement analysis.** Z-statistics are drawn from a multivariate normal with assumed means `E/SE`, within-arm correlation `rho_in ∈ {0.3, 0.6, 0.9}` and between-arm correlation `rho_btw ∈ {0, 0.3, 0.6}`, three effect scenarios, 20,000 draws per cell and a fixed seed. It reports P(B advances), P(D advances), P(any) and P(both) under the full rule (including the control conjuncts and Holm). It is a sensitivity analysis on assumed inputs, not a power measurement: joint power with real score differences is unknown and is disclosed as such.

## Verification stages (non-scoring)

1. **`verify-parent`.** Stage and child hashes of the Phase D parent, history, preflight and scoring stages; ledger exactly 11 looks; 3,483 rows (854/868/873/888), zero schema violations, no outcome columns, `model_cutoff_utc` equal to the original cutoff and `cutoff_utc` one microsecond earlier, fold counts 3/4/5/6; outcomes hash equals look 11; the twelve outcome variances reproduced by an independent code path to 1e-9; means equal the parent and the blend identity holds.
2. **`verify-history`.** Allowed: reproducing Phase D's established variance and outcome evidence from the required earlier outcomes. Prohibited: any new Phase E candidate evaluation metric (a guard rejects result keys for CRPS, log loss, Brier, coverage, width, slope, gain or interval). Two separate leakage tests: (a) **annual coefficient fitting** poisons all outcomes of seasons ≥ S and confirms fold-S coefficients and forecasts are unchanged, with an independent SVD refit matching to 1e-9, the 2022 fold trained on exactly 2018/2019/2021 and equal to look 8 bit for bit, and the 2015-origin extension altering only 2018/2019/2021 forecasts; (b) **weekly feature generation** poisons only information unavailable at the applicable cutoff (kickoff + 6 h after the cutoff, later weeks, later seasons) and confirms R0, weekly `ppp`, F3-A and blend means unchanged for the affected weeks, leaving legitimately available earlier games untouched. Also the V5 early-file prequential check, evidence-game counts and uncapped completed-game counts for every evidence row.
3. **`freeze-comparators`.** Pin V5 files and hashes, stored sigma (18.12, 18.04, 17.93, 17.90), stored `gaussian_crps` parity to 1e-9. `v5-common` has no persisted artifact in the local lab and is recorded unavailable (non-blocking); Historical V5 is pinned as a stand-in only if it reproduces the documented 2022–2025 identity.
4. **Overtime.** Fact table `ratings-lab/v1/v6-foundation/overtime-facts/9fc64991575e8024`: quarantined OT-evidence games are excluded from regulation-label and OT-magnitude fitting but stay scored on their certified final margin; verified-OT counts per fold reported; no verified-OT sample blocks D.
5. **Classification and FCS.** Crosswalk quarantine empty; FCS probabilities suppressed with the Phase D reason; the exported FCS-row variance never feeds a probability; FBS-vs-FCS gets point-forecast MAE only.
6. **Point-forecast preservation.** Per-row bitwise equality for A and B means, PMF mean equal to `mu` within 1e-8 for D, a hash of (key, `mu_margin`, `mu_total`) equal to the parent export.
7. **Preflights.** Run twice on one clean commit, byte-identical; `readiness_gate.json` separates executed from passed; `declare`, `score`, `report` and the finalist export refuse on any failed gate, blocker, stale import-graph module hash, unpinned stage or missing comparator.

## Governance ladder (P7)

| Level | Conferred by |
|---|---|
| Statistical eligibility | Registered V5 gates in look 12 |
| Incremental contribution | The rules above in look 12 |
| Research finalist selection | The Phase E disposition (at most two) |
| Independent confirmation eligibility | **A separate Phase F contract only.** Not assumed here |
| Production adoption | A separate promotion contract that must resolve Amendment 16 |

Finalist export (or, when no arm advances, the `V5 stands` disposition stage) carries the parent hash, fitted parameters per fold, paired rows, hypotheses (CRPS primary; win log loss under Amendment 18), incremental and control findings, power declaration, exposure statement (no 2026 outcome seen by the blend or any finalist), and `parent_adoption_status: blocked_by_amendment_16`.

## Amendment ledger (all dated 2026-12-18; each loosens nothing)

| Id | Content |
|---|---|
| P1 | Parent wording (above) |
| P2 | F5-A designated the simple frozen-mean benchmark and eligible as a finalist; V5 stays the protocol comparator; exact-tie order A, B, D, E |
| P3 | Incremental advancement rules |
| P4 | Controls, ablations, scale-control rule, conventions |
| P5 | 2015–2017 are documented unavailable warm-up rows; evidence for a headline season uses 2018/2019/2021 and earlier headline seasons only |
| P6 | Phase D erratum: the shuffled-possession blend `blend_pa_v5` retains 0.2157 / 0.2824 = 76.4% of the observed team-score gain; this indicates substantial diversification value and does not directly measure a pure R0/V5 blend, which was never run. Phase D is not reopened |
| P7 | Governance ladder |
| P8 | Multiplicity guard: max-p intersection, Holm over {B, D}, controls as conjunctive gates |
| P9 | Holm family fixed at {B, D} whatever each arm's V5 eligibility; eligibility is a separate gate; the earlier dropped-from-family rule is a reported sensitivity only. A tightening that loosens nothing |

## Verification receipts

All receipts were produced on clean commit `6194e622` and published as lab stages under `ratings-lab/v1/runs/phase-e-<name>-6194e6225f2f/`. No ledger look was registered (the ledger still has 11 looks), no `phase_e_distributions.json` config exists, and no 2026 data was read.

| Stage | Result | Receipt SHA-256 |
|---|---|---|
| `verify-parent` | Passed: 3,483 rows (854/868/873/888), zero schema violations, no outcome columns, fold counts 3/4/5/6, outcomes hash equals look 11, outcome variances reproduced independently (max gap 5.7e-14), blend identity gap 1.4e-14 | `5986bcca9a6811f240a382f4ac8de9b7cdc6cb1bc0dc808f6b8c70eeb935dc1d` |
| `verify-history` | Passed: both leakage tests (annual coefficient fitting; weekly feature generation), independent SVD refit under 1e-14, 2022 fold equal to look 8 bit for bit, 2015-origin extension altered only 2018/2019/2021, no candidate metric keys | `e27cbda459967c03b0d0be2395d75c5e3181fe9e83b577d2a77fea00295d55b1` |
| `freeze-comparators` | Passed: Operational V5 pinned (stored sigma 18.12/18.04/17.93/17.90, `gaussian_crps` parity 0.0); `v5-common` unavailable (non-blocking); Historical V5 **not** pinned as a stand-in because its stored sigma (19.11/18.96/18.74/18.67) does not reproduce the documented identity | `0f2cc8832a1de9811755d2c35a3d150435ab288937f28ee9a38e6cd021ecf830` |
| `convention-offset` | Passed: mean offset 0.00149, max 0.00196 between analytic and integer-support CRPS | `0c18b5c8cd4ba0bb434bc472767101e4d9d9d491bbfee65f24feb207de19da04` |
| `power` | Passed; single-comparison clearance for E = 0.10 is 0.932 / 0.771 / 0.585 (SE 0.029 / 0.037 / 0.046) and above 0.98 for E = 0.19; joint power unknown | `232088e942138b29313d57f8aa85f474c4bfceb17fdd7f4325f64dd2ae5992eb` |
| `preflight` (two runs, byte-identical) | `ready: true`, no failures; stage SHA-256 `ce739c1d71d41c956a9f64f8da722157ce252d0dfe99730a93a775020ff75f74`; `readiness_gate.json` `0f051a85bc6bf7731b563e965eeb0a9d3ca97fc6310375c10feac3b22dc3e5ae` | see stage |

Verified-OT training counts per fold (2022–2025): 82 / 115 / 142 / 175, with 7 / 11 / 16 / 17 quarantined games excluded. FCS (485 rows) is suppressed with `pooled_fcs_entity_inside_the_forecast_mean`.

## Receipts after the corrective engineering (clean commit `6480686c`)

The receipts above were produced before P9, the `Environment` injection, SPA/MCS, F5 reporting and scoring-time convergence, so they are superseded for readiness. The same six non-scoring commands were re-run on clean commit `6480686c` and published under `ratings-lab/v1/runs/phase-e-<name>-6480686c6b38/`. The ledger still has 11 looks, no `phase_e_distributions.json` exists, and no 2026 data was read.

| Stage | Result | Receipt SHA-256 |
|---|---|---|
| `verify-parent` | Passed | `5986bcca9a6811f240a382f4ac8de9b7cdc6cb1bc0dc808f6b8c70eeb935dc1d` |
| `verify-history` | Passed | `e27cbda459967c03b0d0be2395d75c5e3181fe9e83b577d2a77fea00295d55b1` |
| `freeze-comparators` | Passed | `ad5cccc985e7e7e3cdd0b4916322736131d53956136bd3d63aee5f3ad0fffb1b` |
| `convention-offset` | Passed | `0c18b5c8cd4ba0bb434bc472767101e4d9d9d491bbfee65f24feb207de19da04` |
| `power` | Passed (now carries `null_fwer_comparison`) | `612cbefe265ebb0a065de3bfcdb96ba92e7a82d5f1874cf93c5008856d80f945` |
| `preflight` (two runs, byte-identical) | `ready: true`, no failures; pooled scale control discriminating in all four folds; `readiness_gate.json` `93025118bb557cf1436f549cdc4393996ce6b28cdc8ea5af65cc2d5481593174` | see stage |

## Non-scoring end-to-end rehearsal (synthetic outcomes)

`scripts/research/phase_e_rehearsal.py` drives `declare`, `score`, `report` and `export` through an explicit `Environment` in an isolated temporary lab (read-only copies of the pinned Phase D stages, a synthetic 11-look ledger, a temporary declaration file). Every outcome is synthetic, a guard refuses any storage root equal to or under the canonical lab, the real config path or the canonical ledger, and no rehearsal stage was written to the canonical lab. Invocation: `CFB_LAB_LOCAL_ROOT=<lab> PYTHONPATH=src:. uv run python scripts/research/phase_e_rehearsal.py --store <dir> --scale full`.

- All ten cases realized their intended branch at full scale (2,998 FBS and 485 FCS rows): no finalist ("V5 stands" disposition), A only, B advancing, D advancing while B fails, two finalists, non-discriminating scale, nine of nine injected integrity failures propagated per the dependency map, duplicate `score` refused, `report` reproducing every output hash, and finalist and disposition exports validating.
- Two full runs with the same seed produced byte-identical receipts and summary. Wall-clock time (about 17.5 minutes per full run) is only in `runtime.json`.
- The official `verify-history`, `freeze-comparators` and `power` stages exist only for the canonical commit, so the rehearsal lab copies them and stamps them `rehearsal_copy_of`.
- Marginal cases: B's lower bound over A in case 3 is close to the gate (Holm-adjusted p about 0.034) and stable under the fixed seed.

## Implementation decisions and diagnostics

- **Library** `src/cks_picks_cfb/ratings_lab/predictive_distributions.py` and **runner** `scripts/research/phase_e_distributions.py`; `declare --authorized`, `score`, `report` and `export` are implemented and unit-tested but have never run on real data. They refuse without the readiness gate, a pinned stage, a comparator and ledger count 11.
- **Scale control.** Pooled `cv` of `sigma_B` is 0.070 (folds 0.073 / 0.073 / 0.060 / 0.070), above `tau = 0.03`, so `B_perm` and `D_perm` are discriminating in every fold. Fitted B slopes: `b1` about 0.26–0.29 in every fold, `b2` 0 / 0.009 / 0.006 / 0 (the constant-in-gap slope sits at its lower bound in two folds).
- **Simulation (sensitivity, not power).** P(any shape arm advances) across 27 cells: 0.002–0.016 with no shape value, 0.19–0.42 with modest shape value, above 0.99 with clear shape value. Three cells needed a nearest-positive-semidefinite correlation adjustment (flagged `psd_adjusted`).
- **Expected-gain sensitivity does not reproduce the contract's 0.10–0.26 range.** Computed from Phase D's earlier-season variances the A-versus-V5 expected CRPS gain is 0.27–0.34 by season (Gaussian, t8, t5 agree within 0.005). The contract's 0.19 projection therefore appears conservative; MAE and sigma alone do not identify the gain and this is an assumed-input sensitivity.
- **Resolved ambiguities.** "Twelve variances" means 3 parents by 4 seasons for the margin target (totals compared too); any quarantined game counts as quarantined OT; F5-R is a logistic recalibration of A's win probability; `D_perm` is labelled by `scale_control_status` (`constant`: identical to D and not applicable; `non_discriminating`: a differing forecast whose control cannot be told apart from D); the incremental SE assumption in the simulation is 0.006 with V5 SE 0.037.
- **Library caveat.** The spurious `RuntimeWarning: invalid value in matmul` flags in `predictive_distributions.py` are resolved by `einsum`. The remaining flags in `scoring.py:281` and `phase_d_selection.py` (protected files) are reported only; results are finite and checked by the PMF gates.

## Concrete blockers before look 12 (historical; all resolved by the 2026-12-19 authorization and run)

1. Owner authorization to declare and register look 12 (not conferred by this work).
2. `compute_scoring`, `evaluate_arms` and the finalist export have now run end to end on real pregame structure with synthetic outcomes (the rehearsal above); they have not run on real outcomes, which only look 12 provides.
3. Historical V5 stand-in is unpinned (documented identity not reproduced); `v5-common` unavailable. Both are non-blocking and recorded.
4. `verify-history` takes about 6 minutes cold (`f3.assemble`).

## Look 12 results

Recorded 2026-12-19. Exploratory: every headline season was examined before. 2,998 FBS-vs-FBS games, 2022–2025. Gains are the simpler arm's CRPS minus the complex arm's CRPS on identical rows (positive favors the complex arm); intervals are 95% season-week block intervals.

**Amendment 16 restriction.** `parent_adoption_status: blocked_by_amendment_16`. The Phase D parent and the finalist carry no operational adoption and no holdout eligibility. The shuffled-input controls `B_perm` and `D_perm` also clear every V5 gate (`amendment_16_controls_clearing_v5_gates: [B_perm, D_perm]`), so clearing the V5 gates is not by itself evidence for the probability model; it mostly reflects the blend's improved mean. Only the incremental rules speak to Q2.

**Integrity.** `integrity.failed` is empty and `invalidated_claims` is empty. No shared input (`V5`, `outcomes`) failed, and no arm failed. Scoring convergence: zero games over tolerance, zero games with errors, zero outcomes outside the frozen support.

### Disposition

| Arm | Advances | Reason |
|---|---|---|
| A | No | Not V5-eligible: recalibration slope 1.158 is above 1.15 |
| **B** | **Yes** | V5-eligible, `LB(B > A) > 0`, `LB(B > B_perm) > 0` |
| D | No | `LB(D > B_unitbin) <= 0`, `LB(D > D_plc) <= 0`, Holm guard |
| E | No | Deferred: no cutoff-valid joint draws or calibrated `u_i` |

**Finalists: B only** (maximum two).

### V5 gates (answers Q1)

| Arm | CRPS gain vs V5 (mean, 95% block interval) | Recalibration slope (0.85–1.15) | 90% coverage (0.87–0.93) | MAE non-regression |
|---|---|---|---|---|
| V5 (reference) | — | 1.022 | 0.924 | — |
| A | 0.198 [0.116, 0.274] | **1.158 (fails)** | 0.911 | pass |
| B | 0.209 [0.130, 0.281] | 1.137 | 0.911 | pass |
| D | 0.221 [0.139, 0.299] | 1.133 | 0.906 | pass |

Every gain exceeds the 0.025 floor and has a positive lower bound. The MAE non-regression gates pass for the blend mean against V5 (margin MAE 0.25 points better overall, total MAE 0.56 better; better in every season and in weeks 1–4). The calibration slopes are well above V5's and B and D sit close to the 1.15 ceiling.

### Incremental and control comparisons (answers Q2)

| Comparison | Mean gain | 95% block interval | Raw p | Observed MDE |
|---|---|---|---|---|
| B > A (rule) | 0.0103 | [0.0030, 0.0183] | 0.0080 | 0.0107 |
| B > B_perm (rule) | 0.0262 | [0.0139, 0.0384] | 0.0010 | 0.0175 |
| D > A_unitbin (rule) | 0.0215 | [0.0074, 0.0355] | 0.0020 | 0.0200 |
| D > B_unitbin (rule) | 0.0112 | [−0.0006, 0.0233] | 0.0750 | 0.0175 |
| D > D_plc (rule) | 0.0100 | [−0.0018, 0.0224] | 0.1249 | 0.0178 |
| D > D_noKey (reported) | 0.0062 | [−0.0036, 0.0164] | 0.2469 | 0.0147 |
| D > D_perm (reported) | 0.0228 | [0.0107, 0.0353] | 0.0010 | 0.0179 |
| D_noKey > B_unitbin (reported) | 0.0049 | [0.0030, 0.0069] | 0.0010 | 0.0028 |

**Holm over the fixed family {B, D}:** B raw 0.0080, adjusted **0.0160**; D raw 0.0750, adjusted **0.0750**. B clears 0.05; D does not.

B's lower bound over A is 0.0030. Its mean (0.0103) is just below the observed MDE (0.0107): B's added value over the constant-scale Gaussian is real by the frozen rule but small. D's shape claim is unresolved: its lower bounds against `B_unitbin` and `D_plc` are slightly negative. The note in `decision.json` applies: insufficient evidence of additional shape improvement; this does not establish that D's improvement comes from B.

### Practical magnitude (gain vs V5)

| Arm | CRPS points | % of A's CRPS | Log-loss equivalent | Brier equivalent | Observed MDE (vs V5) | Above floor 0.025 by |
|---|---|---|---|---|---|---|
| A | 0.198 | 2.13% | 0.0100 | 0.0040 | 0.115 | 0.173 |
| B | 0.209 | 2.24% | 0.0092 | 0.0036 | 0.109 | 0.184 |
| D | 0.221 | 2.37% | 0.0090 | 0.0036 | 0.115 | 0.196 |

B's gain over A is 0.0103 CRPS points, about 0.11% of A's CRPS (A's CRPS is about 9.31; B's is 9.300). All arms are well above 0.025 against V5; only the B-over-A margin is close to its MDE. Season gains for B vs V5: 0.172 (2022), 0.230 (2023), 0.225 (2024), 0.207 (2025). Weeks 1–4: 0.150.

### Scale control

`scale_control_status`: **discriminating** in 2022, 2023, 2024, 2025 and pooled (`tau = 0.03`). `D_perm` is reported only and never entered D's advancement.

### Reported-only diagnostics

- **SPA / MCS (CRPS):** SPA p = 0.000 (every arm beats V5). MCS at alpha 0.10 keeps only D; it eliminates V5 (p 0.000), A (0.000) and B (0.043). **Log-loss MCS** keeps A and B and eliminates V5 (0.0005) and D (0.067). These do not alter the frozen decision.
- **Dropped-rule sensitivity** (no fixed Holm family): same finalist, B; Holm-adjusted B 0.0160, D 0.0750.
- **Holm over three V5 claims** (A, B, D): 0.0030 each.
- **Amendment 16 controls clearing V5 gates:** `B_perm`, `D_perm`.
- **F5-R recalibration reference:** reported, never a finalist (`finalist_eligible: false`).
- **FBS-vs-FCS (485 games):** margin MAE blend 14.49 vs V5 16.00; total MAE 12.63 vs 12.64; probabilities suppressed (pooled FCS entity inside the forecast mean).
- **Null FWER synthetic sensitivity:** under every assumed null correlation, family-wise error stays below 0.019; decides nothing.

### Evidence

- Ledger entry 12: family `v6_phase_e_predictive_distributions`, arm `predictive_distributions`, run `phase-e-distributions-c427fa518666`, commit `c427fa518666d0eb78f5081cb9645a7fbedc0422` (declaration commit `c427fa51`), protocol hash `47678b7d83ff52ed5afe9c1cbe96287475dca5eebf7e185bb277aa1ec6c88785`.
- Preflight stage: `ratings-lab/v1/runs/phase-e-preflight-6480686c6b38/preflight.json` (readiness receipts reused from `6480686c`; module hashes verified equal).
- Scoring stage: `ratings-lab/v1/runs/phase-e-distributions-c427fa518666/scoring.json`, SHA-256 `cda3bef098f7e340fd161f3e49b6b2629243e3cfb35a491d7478c06859c9744e`.
- Runtime stage: `.../runtime.json`, SHA-256 `2e24eadc8bc87bb42e1d5e54d17d4dcec072c70f1af50860bb7e7b0861d58f56`.
- Output hashes (reproduced by `report`):
  - `decision.json` `a7677bbfd1158e47428e65229669d6d00708117714e57f9a526a7ad7ee3b1bef`
  - `metrics.json` `64da1c3849ee520cd1d51936edd06a3a8aa4f7b69dd18abe93cc65ef9a149e08`
  - `folds.json` `08eaacde4a536b67385792995e8ac826b2fa2dcb1b71e135793f256dbb72321a`
  - `paired_scores.parquet` `a5b402d95e37688ea88bccb668e269109c33e0200f1b2d30c41b59f1ca78f56b`
  - `forecast_rows.parquet` `111e0979a76bd627daeff6dbd755b5b3a3dea11dfe2dce518656ba12ad0d9a5a`
  - `outcomes.parquet` `d1f6e6bc0af753669f533e39e786013c70ffe63068e8ee73c5731f5a3e7000e5`
- Finalist export: `ratings-lab/v1/runs/phase-e-finalists-c427fa518666/finalist-export.json`, SHA-256 `80d9982594d0efc93087ba90996896920da144c3d3575ba69f81beba2579888f`; `handoff.json` `3c5cbaecc965e0e63810973c6bcbaae968e714ae2f6aae5614c0ba2971c791d9`; `paired_rows.parquet` `7263a0eba3f7b1a9c2ec77c1a31c57b5f5ad74a2a4bbccc8d2683024cc0ec90f`. The export carries `parent_adoption_status: blocked_by_amendment_16`.

### Handoff

Both decisions are owner-only: first the [Amendment 2 (E2) decision](../2026-12-14/v6-research-completion.md#amendment-2), then Phase F authorization. Nothing here authorizes either.

## Clarification (2026-12-19): Phase F eligibility

This section is a dated addition; no earlier sentence above is changed. The look 12 phrase "no holdout eligibility" means that neither the Phase D blend nor finalist B has **authorized** Phase F eligibility today. Independent confirmation eligibility is a separate Phase F governance decision (P7). Amendment 16 is unchanged, and the look 12 disposition is unchanged.
