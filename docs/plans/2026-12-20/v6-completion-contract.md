# V6 completion contract: governance freeze, historical scorecard, claim-matched control and the path to confirmation

- **Status:** Approved 2026-12-20 for the governance freeze (amendments 19–21 applied) and for implementation and execution of Tasks 2–4. Phase F declaration, one-time scoring and production promotion are **not** authorized.
- **Created:** 2026-12-20
- **Planner:** Sol
- **Approval source:** Owner, 2026-12-20: approved the bundled gate G1–G5 and this contract, with the implementation clarifications recorded in [Owner clarifications](#owner-clarifications-2026-12-20).
- **Implementation log:** Planning: `session_logs/2026-12-20/06-v6-completion-contract.md`. Each task records its own log under `session_logs/`.
- **Commit policy:** Separate documentation commit for the governance freeze (this change). Each task commits locally on its own branch and merges into local `dev`. No push.
- **Context:** Builds on the [pre-Phase F review](v6-pre-phase-f-review.md), which is not repeated here.

## Goal and acceptance

Finish the remaining pre-confirmation work in one contract: freeze the confirmation rules, publish the historical scorecard of the frozen candidates, validate the claim-matched negative control outcome-blind, and establish whether the 2026 holdout inventory can support a full-season confirmation.

Done when: amendments 19–21 are in the protocol and its YAML mirror; the historical scorecard is published with a deterministic receipt; the control validation records PASS, FAIL or INCONCLUSIVE; the inventory records "confirmation-eligible" or "inventory complete, confirmation blocked" with the affected weeks and inputs named; the ledger still holds 13 looks; and no 2026 residual, real 2026 forecast or held-out scoring label exists.

## Completion checklist

| Item | State |
|---|---|
| Candidates developed and selected (Phases C–E, E2) | Finished |
| Look 13 scored, reproduced, documented | Finished |
| Governance freeze, amendments 19–21 | **Finished** (this change) |
| Task 2: historical scorecard | **Done** 2026-12-20; [results](v6-historical-scorecard.md); two-run byte-identical receipt; ledger 13 |
| Task 3: synthetic control validation | **Done: FAIL** (V4 spread); amendment 21 not operative; see Results below |
| Task 4: 2026 holdout inventory | **Done: inventory complete, reproducible; confirmation blocked** (Weeks 0–6 all inputs, Week 7 and Week 14 named inputs); D7 is the owner's decision |
| Frozen 2026 forecast machinery and generation, outcome-blind rehearsal | **Not authorized**; separate authorization |
| Phase F declaration and one-time scoring | **Not authorized**; exact text "Authorized: score Phase F." |
| Production promotion | **Not authorized**; separate promotion contract |

## Owner clarifications (2026-12-20)

- G1–G3 and G5 are approved as proposed. G3 is contingent on the validation criteria below.
- An inconclusive validation, including insufficient simulation support or an undefined conditional rate, **cannot activate amendment 21**. On FAIL or INCONCLUSIVE the original rules stay, the result is reported, and the control is **not** revised or retuned automatically.
- G4 authorizes Tasks 2–4 only. The inventory may read pinned 2026 inputs read-only for provenance, coverage and timing. It does **not** extend to evaluating 2026 candidate performance, accessing held-out scoring labels for evaluation, generating real 2026 forecasts, computing residuals or consuming the confirmation opportunity.
- If timing evidence is missing, document the affected inputs and weeks and keep "confirmation blocked". D7 stays a separate owner decision.
- Both margin and total confirmation are required for full V6 point-forecast promotion eligibility. Single-target success is partial confirmation. V5 stays operational until a separate promotion decision.
- Probability labels in the scorecard: V5 uses its own forecast mean and stored sigma; Phase E arms A and B use the frozen blend mean.
- Claude's research and Gemini's infrastructure work stay isolated.

## 1. Frozen candidates and confirmation rules (amendment 19)

| Role | Candidate | Definition |
|---|---|---|
| Comparator | Operational V5 | The forecast served at each week's pre-week cutoff (inventory pin), not a later revision |
| Point finalist 1 (leading) | **Stack** | Phase D blend plus the E2 additive layer: team points = blend + β·z(M), five inputs, ridge scales τ = 0.50 |
| Point finalist 2 (simpler) | **Blend** | ½(F3-A + V5) per team |
| Probability finalist | **B on the blend** | Variable-scale Gaussian on the frozen blend mean. No parameters transferred to the stack |

Each model is fit once through 2025 under its registered procedure, with coefficients and constants frozen and hashed before any 2026 forecast exists. No 2026 residual enters any fit. The interaction, F3-A alone, R0, F1, P1–P4, B1s and B3 are not finalists.

**Population.** 2026 regular-season FBS-vs-FBS games, Weeks 0–15, one full-season claim. FBS-vs-FCS games are reported separately. A Weeks 7–15 table may be reported as description, never as the claim.

**Hypotheses.** One Holm family (α 0.05, two-sided 95% season-week block intervals): each point finalist against V5 on margin MAE and on total MAE (four hypotheses).

**Gates.** Pooled Weeks 0–4 MAE not worse than V5 on margin and total; no target worse than V5 by more than 0.10; margin and total identities hold; claim-matched control conditions when amendment 21 is operative.

**Probability family** (separate Holm family, as registered): B against V5's stored-sigma Gaussian on `win_prob` log loss (gain at least 0.0025) and on CRPS (gain at least 0.025), slope 0.85–1.15, 90% coverage 0.87–0.93. B is confirmable only for the blend mean. If the stack is the selected point model, B's result is informational and win-probability display stays deferred.

| Result | Condition | Consequence |
|---|---|---|
| **Confirmed: stack** | Stack passes every gate on margin and total, and beats the blend on team-score MAE with a lower bound above 0 | Eligible for a promotion contract |
| **Confirmed: blend** | Blend passes every gate on both targets and the confirmed-stack condition is not met (including a stack that passes but does not beat the blend) | Eligible for a promotion contract |
| **Partial confirmation** | A candidate passes on one target only | Recorded. V5 stays operational. A target-specific promotion contract is an owner option |
| **Unsuccessful** | Both candidates scored and neither confirms | Each ends as scored; no tuning or rerun. **V5 retained** |
| **Not evaluated** | Timing proof or any required receipt missing | No confirmation occurs; V5 retained; 2026 not declared spent; P3's 2027 forward test unchanged |

Confirmation is not production adoption. Adoption needs a separate promotion contract covering integration, verification, publication and rollback.

## 2. Amendments applied

Amendments 19, 20 and 21 are recorded in the [research protocol](../2026-11-12/02-offseason-research-protocol.md#amendment-2026-12-20-owner-approved-amendments-19-to-21) and mirrored in `conf/research/offseason_2027/protocol.yaml`. Amendment 21 is recorded as inoperative until the Task 3 receipt reads PASS.

## 3. Tasks

| # | Task | Status | Files owned | Worker |
|---|---|---|---|---|
| 1 | Governance freeze: amendments 19–21, YAML mirror, roadmap and program-header status corrections, this contract | **Done** (this change) | protocol, `protocol.yaml`, roadmap, program header, this contract | Orchestrator |
| 2 | Historical scorecard | **Done** | `scripts/research/historical_scorecard.py`, `conf/research/offseason_2027/historical_scorecard.json`, `tests/research/test_historical_scorecard_readout.py` (renamed to avoid a basename collision with `tests/test_historical_scorecard.py`), `docs/plans/2026-12-20/v6-historical-scorecard.md` | worker-large |
| 3 | Synthetic control validation | **Done: FAIL** | `src/cks_picks_cfb/ratings_lab/claim_control.py`, `scripts/research/claim_control_validation.py`, tests, a results section appended to this contract | worker-large |
| 4 | 2026 holdout inventory (extended Task 4) | **Done: confirmation blocked** (read-only, no evaluation) | `scripts/research/export_2026_holdout.py`, `tests/test_export_2026_holdout.py`, the holdout contract entry | worker-large |
| 5 | Frozen forecast machinery, real 2026 forecast generation, outcome-blind rehearsal | **Requires separate authorization** | not yet assigned | not yet assigned |
| 6 | Phase F declaration and one-time scoring | **Requires separate authorization** ("Authorized: score Phase F.") | not yet assigned | not yet assigned |
| 7 | Production promotion | **Requires a separate promotion contract and decision** | not yet assigned | not yet assigned |

Tasks 2, 3 and 4 are independent and run in separate worktrees. Task 4 touches no other task's files. Required validation for each: focused tests, `make check`, `git diff --check`, `uv run mkdocs build --strict`.

### Task 2: historical scorecard (descriptive readout under amendment 20)

**Inputs, hash-verified against their stage records before use:**
- Look 13 stage `e2-look13-scoring-ecf6be53c35c`: `predictions.parquet` columns `blend`, `add`, `v5`; `outcomes.parquet`.
- Phase D stage `phase-d-selection-70b2483344b4`: `pairs.parquet` (V5, F3-A, blend per team side) and `outcomes.parquet`.
- Phase E stages `phase-e-distributions-c427fa518666` (`metrics.json`) and `phase-e-finalists-c427fa518666` (`paired_rows.parquet`).

Interaction and placebo columns are excluded. The interaction is closed and not reopened.

**Reproduction anchors (stop if any fails):** blend and V5 agree game by game across the look 13 and Phase D sources; V5 9.586 / 13.345 / 13.490 and blend 9.303 / 13.096 / 12.932 (team / margin / total) reproduce; blend-over-V5 gains and `H_add` 0.0870 reproduce; 2,998 games; 815 early-season games.

**Tables, declared before running:**

| Table | Content |
|---|---|
| T1 headline | V5, F3-A, blend, stack: team-score, margin and total MAE; absolute and percent improvement over V5; stack over blend |
| T2 by season | Same, 2022–2025 |
| T3 early season | Same, weeks ≤ 4 (815 games) and weeks > 4 |
| T4 uncertainty | Registered intervals where they exist (blend over V5, `H_add`). For new pairs (stack over V5, stack over blend, margin and total) the same method: 2,000 season-week blocks, seed 20260928, shared index, plus a game-level sensitivity interval. Descriptive, not a test |
| T5 probabilistic | Phase E registered results with the mean stated per row: **V5 uses its own forecast mean and stored-sigma Gaussian; A and B use the frozen blend mean.** Log loss and Brier from the frozen win probabilities; slope and coverage as registered. No probabilistic evaluation exists for F3-A or the stack |
| T6 plain language | "Average miss on a team's final score" for margin and total, in points and percent, with three reading lines |

Every table carries: "exploratory: 2022–2025 development seasons, produced after look 13, not independent confirmation, no effect on any disposition." Stack margin and total MAE are derived from frozen predictions and were never registered gates.

**Execution:** commit the declaration (`conf/research/offseason_2027/historical_scorecard.json`: input hashes, table spec, code hash), run from the clean declaration commit, repeat byte-identically twice, write a receipt (inputs, code commit, output hashes, command) to `ratings-lab/v1/readouts/historical-scorecard-<commit12>/` and an entry in the readout register (not the ledger), and commit the results document. The ledger must hold 13 looks before and after. The run refuses to overwrite.

### Task 3: synthetic control validation (outcome-blind)

**Claim tested.** The candidate's departure from V5 contains game-specific information that improves forecasts beyond any generic transformation of V5. It does not test mechanism and cannot separate diversification from other game-specific content. It removes generic shrinkage and constant or role-level bias correction.

**Construction (`claim_control.py`, pure, outcome-free).** For each candidate K, increment `Δ_K = K − V5` per team row. Control variant m is `V5_g + Δ_π_m(g)`.
- The unit is the game. Game g receives game π(g)'s home and away increments together, so roles, paired structure and the margin and total identities are preserved.
- Strata: season × week-group (adjacent weeks merged to at least 60 games, span at most 3, never across seasons, merge rule from `e2_placebo`). Within a stratum, three tiers by V5 expected total and, within each tier, three bands by V5 expected margin (nine cells). A cell under 4 games merges into the adjacent band, then the adjacent tier. Matching on V5 level preserves the generic dependence of the increment on V5.
- Derangement: random permutation within each cell with no fixed point (repair as in `_repair`), 20 variants. Seed: first 8 bytes of SHA-256 of (20260928, m, season, first week of the group, cell id). Reuse `stratum_seed` and `_repair` from `e2_placebo`. Report the merged-cell share and the cross-variant spread of control loss. The aggregate control is the mean of per-variant losses.

**Simulation design.** Real pregame structure of the 2025 season (about 760 games, matching 2026), the registered V5, blend and stack forecasts as inputs (forecasts only, no outcomes), residual variances from the registered Phase D estimator, **500 replicates per scenario**, fixed seed:

| Scenario | Truth relative to V5 | Candidate increment |
|---|---|---|
| S0 no information | Truth = V5 | Real increment |
| S1 random noise | Truth = V5 | Independent noise with the real increment's variance |
| S2 bias correction | Truth shifted by a constant home-role bias | Matching constant shift |
| S3 generic shrinkage | V5 shrunk toward the mean at the real size | Same shrinkage |
| S4 game-specific, weak (s = 0.5) and strong (s = 1.0) | V5 + s × real increment shape, zero mean shift | Real increment |
| S5 mixture | Half generic, half game-specific | Real increment |

**Pre-registered criteria and the handling of insufficient support.** Every rate is computed over its stated denominator, with one-sided 95% Wilson bounds.
- V1 size: under S0 and S1, the candidate is "confirmed" in at most 5% of replicates.
- V2 tracks generic gain: under S2 and S3, among replicates in which the candidate clears the V5 gates, the control also clears in at least 80%.
- V3 discriminates: under S4 strong, the control clears in at most 10%, and the candidate's gain over the control has a lower bound above 0 in at least 80%.
- V4 stability: cross-variant spread of mean control MAE at most 0.02 points; merged-cell share at most 5%.
- **PASS** requires every criterion to hold with its Wilson bound on the passing side. **FAIL** if any criterion's point estimate violates it. **INCONCLUSIVE** otherwise, including any criterion whose denominator has fewer than 100 replicates (an undefined or unsupported conditional rate). Only PASS activates amendment 21.
- S4 weak and S5 are reported with no criterion.
- One run with the fixed settings. No automatic revision, retuning or rerun with a larger sample. After FAIL or INCONCLUSIVE the owner decides whether to authorize anything further. The original amendment 16 rules continue to govern.

**Receipt.** `claim-control-validation-<commit12>` with inputs, seeds, per-scenario rates and bounds, and a single verdict field. The ledger is untouched.

### Task 4: 2026 holdout inventory

Implements the [Task 4 amendment](../2026-11-12/05-holdout-replay-readiness.md#task-4-amendment-full-2026-export-draft-2026-12-13) as extended here.
- Manifest lineage through `w16_v1`; `w16_epa_v1` and `w16_epa_v2` excluded with a regression test.
- Week 0–15 coverage table: source manifest, cutoff, football inputs and hashes, quote coverage. Weeks 0–6 provenance stated or the gap listed.
- Per-input availability timing against each week's cutoff; unverifiable inputs are listed, not passed.
- Week 7 quote rule unchanged (owner decision 2026-11-24). Market coverage never blocks.
- Lineage and exposure audit: shared components between the finalists and the exposed candidates (baseline, B1s, B3, P1–P4), and a disclosure of the comparator's public record.
- Two runs with identical hashes at `~/cfb_ratings_lab_v6/output/holdout-2026/`.
- **Access limits:** read-only pinned inputs for provenance, coverage and timing. It does not read held-out scoring labels for evaluation, evaluate any candidate, generate real 2026 forecasts or compute residuals. Stop and report if a pin does not resolve or a step needs a provider call.
- **Result states:** "inventory complete, reproducible" and either "confirmation-eligible" or "confirmation blocked" with the affected weeks and inputs. D7 stays a separate owner decision.

**Template for a reduced population, if the owner chooses to consider one (not authorized, not a fallback).** A prospective amendment before any 2026 outcome is accessed, containing an outcome-blind power assessment for the reduced population, the statement that no Weeks 0–4 claim can be made on 2026, the early-week gate carried to the 2027 forward test, and the preserved Weeks 0–6 exposure disclosure.

## 4. Sequence and milestones

1. M1 approval gate. **Done.**
2. M2 amendments applied and committed. **Done** (this change).
3. Tasks 2, 3 and 4 run in parallel. M3 scorecard published; M4 control receipt; M5 inventory verdict.
4. If M5 reads "confirmation blocked": the owner decides D7 once (recover evidence, or a prospective Weeks 7–15 amendment). No automatic fallback.
5. After M3–M5, a separate authorization for Task 5 (frozen fits hashed, forecast machinery, outcome-blind rehearsal, real 2026 forecast generation). M6.
6. Declaration commit, then "Authorized: score Phase F." M7 and M8.
7. Promotion decision only after confirmation.

## Deferred backlog (non-blocking)

Rerunning the original controls (`blend_pa_v5`, `add_plc`) on 2026; a probability model on the stack mean; the point-scale rating system; E3, tempo and matchup uncertainty; per-input attribution of the additive layer; F1-B as a specialist; a pure R0/V5 reference; durable R2 lab storage (local storage with recorded hashes suffices); revisiting the interaction.

## Boundaries

No new scoring, no ledger look, no rerun of look 13, no refitting or optimization, no interaction analysis, no edits to frozen artifacts, no Production, Neon or V5 bundle change, no real 2026 forecast generation, no push. Claude's research and Gemini's infrastructure work stay isolated: no task touches `src/cks_picks_cfb/season/archive/` or the `n1a`/`n1b` worktrees.

## Validation

Each task: focused tests, `make check`, `git diff --check`, `uv run mkdocs build --strict`. Negative cases required: a wrong hash refuses; a registered statistic that fails to reproduce stops the run; the ledger count is unchanged at 13; the control builder never reads an outcome column, keeps home and away together and has no fixed points; the inventory refuses a pin that does not resolve.

## Handoff/amendments

- **Resume gate:** met for Tasks 2–4. Tasks 5–7 need their own authorization.
- **Commit policy:** local commits; no push.
- **Amendments:** none recorded. A mechanical amendment may proceed only if architecture, interfaces, scope and acceptance are unchanged; a material conflict stops work and returns to the owner.

## Results: Task 3 synthetic control validation

**Verdict: FAIL. Amendment 21 is not operative.** The original amendment 16 rules continue to govern Phase F. The control is not revised, retuned or rerun.

One run from clean code commit `ffc731a4c0db` (full hash `ffc731a4c0db206c3a56aec2696b36e28a090aee`), 762 games of the 2025 pregame structure, 500 replicates per candidate and scenario, 20 variants. Receipt: `ratings-lab/v1/runs/claim-control-validation-ffc731a4c0db/receipt.json` (SHA-256 `99f8b3431e03b233e04adba0025ee00edca12c85dd8def82654a698f8db46e4f`). Inputs are the 2025 rows of the look 13 predictions file (V5, blend, stack team points; no outcome file opened) and the Phase D variance estimator (2025 margin 287.42, total 275.25). Outcomes are synthetic. The ledger held 13 looks before and after.

Definitions fixed before the run (the contract left them open): candidates are the blend and the stack, and every criterion must hold for both. A forecast clears when, on margin and total, the lower 95% week-block bound of the V5-minus-forecast MAE gain is above 0 and the weeks 0 to 4 gain is not below 0. Cross-variant spread is the max-minus-min of the per-variant mean control MAE, averaged over replicates and taken at the worst scenario, target and candidate. Wilson bounds are one-sided 95%.

| Criterion | Blend | Stack | Status |
|---|---|---|---|
| V1 confirmed under S0 and S1 at most 5% | 0/500 and 0/500 (upper 0.005) | 0/500 and 0/500 (upper 0.005) | holds |
| V2 control clears given candidate clears, S2 / S3, at least 80% | denominators 7 / 3 | denominators 12 / 1 | unsupported (under 100) |
| V3 control clears under S4 strong at most 10% | 0/500 (upper 0.005) | 0/500 (upper 0.005) | holds |
| V3 candidate gain over control has a lower bound above 0, at least 80% | 402/500 = 0.804 (lower 0.773) | 480/500 = 0.960 (lower 0.943) | blend undetermined, stack holds |
| V4 spread of control MAE at most 0.02 | worst 0.374 | worst 0.441 | **violated** |
| V4 merged-cell share at most 5% | 0.0 | 0.0 | holds |

The FAIL comes from V4: the range of per-variant control MAE across the 20 variants averages about 0.3 to 0.44 points in the scenarios with a real increment, an order of magnitude above 0.02. The 0.02 limit appears unattainable for a roughly 760-game season under this definition; that is recorded as a finding, not acted on. V2 could not be evaluated because the candidates almost never clear under S2 and S3.

Reported without criterion (candidate clears / control clears / gain over control positive, out of 500): blend S4 weak 1 / 0 / 95, stack S4 weak 0 / 0 / 173; blend S5 0 / 0 / 82, stack S5 0 / 0 / 151; blend S4 strong candidate clears 70, stack 141. Week-group merged share of games is 0.92 (about 50 games per week, so most weeks pair). Any further validation needs a new owner authorization.

## Results: Task 2 and Task 4 summary

- **Task 2:** published in [the historical scorecard](v6-historical-scorecard.md). All reproduction anchors passed; the V5 team-score anchor is gated on the registered Phase D value (9.58545), the contract's quoted 9.586 being a double rounding (owner decision 2026-12-20). The contract text was not edited.
- **Task 4:** inventory complete and reproducible (two runs, identical hashes). Confirmation is blocked: Weeks 0–6 have no pre-cutoff manifest (every football input unverified), Week 7 has `observations`, `scoring_events`, `venues`, the exceptions file and the manifest capture stamped after the cutoff, and Week 14 has the exceptions file committed 61 seconds after the cutoff. Weeks 8–13 and 15 verify. Remediation options and the D7 decision remain with the owner; details in the Task 4 entry of the [holdout readiness plan](../2026-11-12/05-holdout-replay-readiness.md).

## Results: control validation v2

**Verdict: FAIL. Amendment 21 (revised) is not operative.** Literal amendment 16 continues to govern Phase F, and the decision returns to the owner before any declaration. This run did not decide that question. The Task 3 FAIL record above is unchanged.

One run, locked by the [pre-registration](v6-control-validation-v2-preregistration.md) (commit `a62dcf01b071`, full hash `a62dcf01b0715e93f552f062f3e8cd3aa1ccea82`, clean tree; the code is in the preceding commit `347db7b0`). 465 games (2025 weeks 7 to 15), 100 variants, 500 replicates per candidate and scenario, 45 cells in 5 strata, merged-cell share 0. Receipt: `ratings-lab/v1/runs/claim-control-validation-v2-a62dcf01b071/receipt.json` (SHA-256 `5e515c8b275ce6129f3cf4c4c67821fd7a3753179cf6bbe7cd57ba9e59c5cd0d`). No outcome file was opened, the ledger held 13 looks before and after, and the run was not repeated.

| Criterion | Blend | Stack |
|---|---|---|
| V1 confirmed under S0 and S1 at most 5% | 0/500 and 0/500: holds | 0/500 and 0/500: holds |
| V2 S2: control clears given candidate clears, at least 80% | 492/492: holds | 498/498: holds |
| V2 S3: same | 344/484 = 0.711 (upper-side bound 0.676): **violated** | 440/500 = 0.880 (lower bound 0.854): holds |
| V3 S4 strong: control clears at most 10% | 0/500: holds | 0/500: holds |
| V3 S4 strong: candidate beats control, at least 80% | 277/500 = 0.554 (lower 0.517): **violated** | 408/500 = 0.816 (lower 0.786): undetermined |
| V4 worst mean Monte Carlo SE of the mean control loss, at most 0.02 | 0.0182 (S3 total): holds | 0.0245 (S3 total): **violated** |
| V4 merged-cell share at most 5% | 0.0: holds | 0.0: holds |

The FAIL has three sources: the blend's S3 V2 rate, the blend's V3 candidate-beats-control rate, and the stack's V4 SE. Support was ample this time (S2 and S3 denominators 484 to 500, against the minimum of 100; expected from the analytic table 490 to 499), so no criterion was unsupported. Observations, not acted on:

- **V4.** The SE is 0.009 to 0.016 in every scenario except S3, where the enlarged increment (stack total) raises it to 0.0245. The pre-registered expectation of about 0.015 assumed a real-scale increment (disclosed in section 2.3 of the pre-registration); the S3 sizing multiplies the increment by up to 31, so the control's variant-to-variant spread grows with it. V4 is the worst case over scenarios as pre-registered.
- **V2 S3, blend.** The matched-cell control retains the slope signal only partly (0.711): within-cell V5 variation is a smaller share of the real slope term than in the stack.
- **V3 beating the control** was foreseen in the pre-registration (blend 0.804 at 762 games in Task 3, 0.554 at 465 games now). Power in a 465-game population is the limiting factor, not the control definition.

Reported, not criteria (candidate clears / control clears / candidate beats control, out of 500): S4 strong blend 65 / 0 / 277, stack 119 / 0 / 408; S4 weak blend 1 / 0 / 57, stack 0 / 0 / 112; S5 blend 1 / 0 / 51, stack 1 / 0 / 102. **S6 (candidate correct, level shift included):** blend 83 / 0 / 281, stack 151 / 0 / 384. A correct candidate with its real increment clears on both targets in 17% (blend) and 30% (stack) of replicates on this population size, which is the power a 465-game season gives at the real increment scale; the control never clears. The matching size formula and analytic power are recorded in the receipt (`size_formula`, `analytic_power`).

No threshold, specification or sample size was changed after the run. Any further validation needs a new owner authorization. Decision for the owner: how Phase F proceeds without an operative claim-matched control (amendment 16 governs), or whether to authorize a different control design or accept a candidate-vs-V5 claim without one.
