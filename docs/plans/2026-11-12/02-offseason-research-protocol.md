# Pre-registered offseason research protocol

- **Status:** Approved (2026-11-12)
- **Created:** 2026-11-12
- **Planner:** Sol
- **Approval source:** The owner approved the Protocol section as written on 2026-11-12, before any 2026 residual was examined ("I'm fine with all of those"), including that a candidate must win on the target it claims, not on both. The values are mirrored in `conf/research/offseason_2027/protocol.yaml`.
- **Implementation log:** Pending (documentation only; `session_logs/2026-11-12/NN-research-protocol.md`)
- **Commit policy:** Separate plan commit before any diagnostics run, so the registration date is verifiable in git history.

## Goal and acceptance

Write down, while 2026 is still unseen as a holdout, how any offseason model candidate will be compared and adopted. The offseason rules in the [backlog](../../planning/offseason-2027-backlog.md) say gates are written before any run; this contract is that record.

Acceptance: the Protocol section is approved and committed before the diagnostics report ([contract 03](03-prediction-error-diagnostics.md)) or any candidate run starts; no later amendment loosens a threshold without a dated amendment entry.

## Baseline and constraints

- Frozen V5 (the accepted 2026-09-21 source family) is the comparison model. The closed V6 ratings lab (`RETAINED_AS_BENCHMARK` on 2026-09-30, did not beat V5) supplies the `v5-common` bridge reference and the evaluation code: `src/cks_picks_cfb/ratings_lab/evaluation.py` (`scorecard`, `paired_comparison`, `common_bridge_predictions`, `frozen_v5_predictions`) and the template `conf/research/ratings_lab_v1/protocol.yaml`.
- 2026 is the clean holdout. No feature, prior, threshold or model choice may use 2026 results or betting win/loss slices ([betting policy](../../modeling/betting_policy.md), [evaluation](../../modeling/evaluation.md)).
- Out of scope: running any candidate, changing V5, releases, the public record.
- Assumption to confirm: the lab's research bucket credentials (`CFB_R2_LAB_*`) are not in `.env`, so lab runs use the local-output exception until the owner provisions the bucket (tracked in the backlog).

## Protocol (to be approved)

- **Populations:** development seasons 2021 to 2025; headline seasons 2022 to 2025 (the corpus of 7,318 frozen V5 rows); 2021 only through the bridge's rolling-origin errors. Earlier seasons in the lab protocol (2015 to 2019) may be used to fit a candidate but never for the headline.
- **Targets:** home-minus-away margin and total points, scored separately.
- **Metrics:** MAE, RMSE, bias, Gaussian CRPS, 90% interval coverage and width, each pooled, by season and by completed-game stage, from `scorecard`.
- **Comparison:** paired bootstrap against frozen V5 and against `v5-common`, 2,000 replicates, seed `20260928`, resampling games (superseded 2026-11-19 by amendment 2: two-sided 95% interval from season/week block resampling; see the entry below).
- **Adoption thresholds (approved):** a candidate is eligible only if, on the 2022 to 2025 headline, the paired 95% interval for the MAE difference versus V5 excludes zero in the candidate's favor on the target it claims; no season's MAE is worse than V5's by more than 0.10 points; 90% interval coverage stays within 87% to 93%; and Weeks 0 to 4 are not worse than V5.
- **Holdout rule:** a candidate is frozen (code, parameters, hashes recorded) before any 2026 scoring. 2026 is scored once, week by week at the original information time, after the 2026-12-13 final close. A failed 2026 score ends that candidate; it is not tuned and rerun. **Refit after the holdout:** once the 2026 score is recorded, the 2027 model is refit on 2021 to 2026 (plus the earlier years the lab allows), and the refit changes no choice made from 2021 to 2025. 2027 then becomes the next clean holdout.
- **Market data:** closing-line value (from the [near-kickoff capture](01-near-kickoff-line-capture.md)) and betting results are monitoring views, never selection criteria.
- **Logging:** every candidate run records the commit, the protocol hash, the seed and the output hashes.

## Ordered changes

1. Owner edits and approves the thresholds above. Done 2026-11-12; the Status line records approval and date.
2. Added (2026-11-12) `conf/research/offseason_2027/protocol.yaml` copying the lab protocol keys, with the approved values and explicit `holdout_season: 2026` and `holdout_scored_once: true` entries. The lab reads its protocol with `yaml.safe_load` into a plain dictionary (`scripts/research/run_v6_tournament.py:181`), so the extra keys do not break it.
3. Link the protocol from the backlog and `docs/modeling/evaluation.md`.

## Validation

`git diff --check`, `uv run mkdocs build --strict`, and the contract is listed in `docs/plans/index.md`. Boundary check: the protocol file parses and its seed and replicate count equal the lab's values.

## Handoff/amendments

Resume gate: met. Next action: task 3, then the diagnostics contract. Amendments are dated entries here stating the reason and the previous and revised values; loosening a threshold after any 2026 residual has been viewed is not allowed.

### Amendment 2026-11-15 (owner approved amendments 7, 9 and 10 of the baseline audit contract)

Source: [V5 baseline audit and model analysis framework](../2026-11-14/01-v5-baseline-audit-and-analysis-framework.md), drafted amendments section. No threshold value changes; each entry is previous state, revised state.

- **7. 2026 exposure.** Previous: 2026 was a holdout scored once. Revised: on 2026-11-15, under owner approval, 2026 weeks 0 to 6 were scored for the baseline and for candidates B1s, B3 and P1 to P4 (zero offsets). 2026 is not a clean holdout for those candidates; the clean forward test is the early weeks of 2027. The rule against loosening any value after a 2026 residual has been viewed stands.
- **9. Frozen candidate for 2027.** Previous: none. Revised: P3 (FBS-vs-FCS indicator plus early conference-tier terms; specification in the contract; script `p4.py`, SHA-256 `30438df9d6d4f9357f2e5f401b2f7ba47bd2054e2d616e836a90156a700f8c09`) is scored once on 2027 regular-season games at completed-game stages 0 to 3 against the baseline. Pass: margin MAE gain at least 0.20 with a two-sided 95% paired interval excluding zero, stage 0 to 3 bias magnitude at most 1.0, and stage 4 MAE no more than 0.05 above the baseline once stage 4 games exist; adoption still requires the existing adoption block. The 2027 offset rule must be fixed before the first 2027 game is scored.
- **10. Selection-season rule.** Previous: none. Revised: a season may select among candidates or set a tuning threshold only if its fit saw at least three earlier training seasons.
- **Not applied:** amendment 8 (FBS-vs-FBS headline population) waits for an explicit owner statement that it is a population definition and not a loosening; amendments 1 to 6 of the contract remain unapplied.

### Amendment 2026-11-15 (second entry; owner approved amendments 8, 3, 5, 6 and 11)

Source: the baseline audit contract's amendments section. Each item is previous state, revised state. No numeric threshold changes.

- **8. Headline population.** Previous: all regular-season games. Revised: the headline population for adoption is regular-season FBS-vs-FBS games (both teams FBS by that season's CFBD membership), per the release universe in `docs/status.md`. FBS-vs-FCS games are not dropped: they are reported separately as a secondary population for every candidate. Owner: approved the FBS-vs-FBS focus while keeping FBS-vs-FCS reported. Recorded as a population definition, not a loosening of any threshold.
- **3. 2022 to 2025.** Previous: described as validation seasons. Revised: previously examined temporal validation evidence; tuning on 2015 to 2019 and 2021 restores no independence. Before the next evaluation batch, candidate families, comparison rules and the way a finalist is chosen are frozen; a ledger of scoring runs records looks and does not remove selection bias.
- **5. Market.** Previous: unspecified. Revised: market comparison is reported only after football-based priorities are frozen, with identical game coverage, verified spread signs, quote provenance, and cutoff-time lines reported separately from closing lines. Using market results to steer research is market-informed prioritization and needs its own explicit approval.
- **6. Benchmark population.** Previous: all games. Revised: regular-season games only (3,483 per target for 2022 to 2025); postseason games are removed from bridge training and calibration as well as scoring.
- **4 (folded into 7).** The 2026 exposure language is carried by the 2026-11-15 entry above, with the restriction that no candidate beyond those listed there is scored on 2026 until a candidate, or a bounded pre-declared set, is frozen.
- **11. 2027 offset rule (provisional).** Previous: none. Revised: P3 and the baseline use the serving pipeline's offsets if it produces them before kickoff; otherwise both use zero. The rule is identical for both arms and fixed before the first 2027 game is scored. The owner accepted this for now; it may be revisited before 2027.
- **Not applied:** amendment 1 (comparator) is to be edited before applying.

### Amendment 2026-11-19 (owner approved amendment 2 of the baseline audit contract: paired-interval method)

Source: [V5 baseline audit and model analysis framework](../2026-11-14/01-v5-baseline-audit-and-analysis-framework.md), proposed amendment 2. Previous state, revised state. No numeric adoption threshold changes: the adoption block already required a 95% interval, and the lab code returned 90%, so this brings the code into line with the protocol.

- **2. Paired interval.** Previous: `paired_comparison` returned a 90% interval (5th and 95th percentiles) while the adoption thresholds named a 95% interval. Revised: the comparison interval for the MAE difference is a **two-sided 95% paired bootstrap interval** (2.5th and 97.5th percentiles), taken from season/week block resampling (whole season-week blocks of games are resampled, 2,000 replicates, seed `20260928`). `paired_comparison` takes an explicit `confidence_level` that defaults to 0.95.
  - **What the block resampling captures:** dependence among games played in the same season-week (shared weather, scheduling and scoring-environment shocks) and the variation in how many games each week contributes.
  - **What it omits:** dependence from the same teams recurring across weeks and seasons, and any dependence across blocks. The interval is therefore conditional on the sampled seasons and weeks, and may be too narrow if team-level error is persistent. This limitation is documented, not corrected.
  - **Sensitivity analysis (declared before any candidate is evaluated):** a game-level resampling interval is reported next to the block interval for every comparison. It is reported only; the adoption gate uses the block interval.
  - **Distinct from prediction intervals:** the 95% comparison interval concerns the difference in MAE between two models. The 90% interval coverage and width metrics describe each model's own predictive intervals and are unchanged.
- **Still open:** amendment 1 (comparator).

## Proposed amendments 12 to 17 (drafted 2026-11-24, not applied)

Source: [V6 research program](../../planning/v6-research-program.md). Applied on 2026-11-24 in the entry at the end of this file, with the matching `conf/research/offseason_2027/protocol.yaml` change. Each amendment adds a requirement and none relaxes a threshold. YAML shown is the proposed diff only.

- **12. Sigma and minimum detectable effect.**
  - Previous: sigma was measured after the fact in the survey.
  - Proposed: before every candidate run, measure sigma against the comparator on the selection seasons and record the minimum detectable effect in the run's contract. If the declared gain bar is below the minimum detectable effect, the contract says so and the result is reported as exploratory.
  - Why it loosens nothing: the 0.20 gain bar and the 95% interval are unchanged; this only adds disclosure.
  - YAML: `power_disclosure: {sigma_declared_before_run: true, mde_declared_before_run: true}`
- **13. Declared families.**
  - Previous: amendment 3 froze families and the finalist rule in general terms.
  - Proposed: each family lists its arms (bounded), the predicted locus of each arm's gain, and its minimum detectable effect before any run. Each family reports a Hansen SPA result (or Model Confidence Set where the question is "which are indistinguishable") with common resample indices across arms.
  - Why it loosens nothing: it adds a family-level test on top of the per-candidate gate.
  - YAML: `families: {declare_before_run: true, report: [spa, mcs], common_resample_indices: true}`
- **14. 2026 finalist cap.**
  - Previous: amendment 4 (folded into 7) restricts 2026 scoring to a candidate or a bounded pre-declared set, with no number.
  - Proposed: at most 3 frozen finalists per target are scored on 2026, once, with a Holm correction across them.
  - Why it loosens nothing: it makes the bound explicit and adds a multiplicity correction.
  - YAML: `holdout_finalists: {max_per_target: 3, multiplicity: holm}`
- **15. Team-clustered sensitivity interval.**
  - Previous: only a game-level sensitivity interval is reported (amendment 2).
  - Proposed: total-MAE comparisons also report a team-clustered interval. It is a sensitivity report; the gate stays the season-week block interval.
  - Why it loosens nothing: no gate changes. This closes the survey's open question.
  - YAML: `paired_interval.sensitivity_reported: [game_level, team_clustered_totals]`
- **16. Negative-control arm.**
  - Previous: none.
  - Proposed: each family includes one negative-control arm (shuffled within-season evidence or a placebo input) run through the same procedure, and reports how often it clears the gate.
  - Why it loosens nothing: it adds a calibration check; a family whose negative control clears the gate is not adoptable on that result.
  - YAML: `families.negative_control_required: true`
- **17. Experiment ledger and look count.**
  - Previous: amendment 3 notes that a ledger records looks.
  - Proposed: every scoring run is logged with run ID, commit, protocol hash, family, arm and cumulative look count, and each reported result states its look count.
  - Why it loosens nothing: it adds reporting and does not change any threshold.
  - YAML: `ledger: {required: true, fields: [run_id, commit, protocol_hash, family, arm, look_count]}`

### Amendment 2026-11-24 (owner approved amendment 1 of the baseline audit contract and amendments 12 to 17)

Source: [V6 research program](../../planning/v6-research-program.md) and the audit's proposed amendment 1. Each item is previous state, revised state. No numeric threshold changes.

- **1. Comparator.** Previous: "frozen V5". Revised: the comparator is **Operational V5**; Historical V5 stays as the reproducibility reference and Closed V6 as a historical comparator; `v5-common` is unchanged. The audit notes this is not uniformly stricter (the repaired model is better pooled but worse at some stages).
- **12 to 17.** Applied as drafted in the section above ("Proposed amendments 12 to 17"), with this addition to 14: the finalist cap is **3 per target** (owner confirmed 2026-11-24). Finalists exclude B1s, B3 and P1 to P4 (their 2026 weeks 0 to 6 were scored on 2026-11-15) and P3 keeps its 2027 forward test.
- **Mirror:** `protocol.yaml` records these keys.

## Proposed amendment 18: probabilistic targets (drafted 2026-11-29, not applied)

Source: [probabilistic modeling research](../../research/probabilistic-modeling-2026-11.md) and the [V6 research program](../../planning/v6-research-program.md), family F5. `protocol.yaml` is not changed by this entry. Existing margin and total MAE gates are unchanged, so nothing is loosened.

- **18. New targets `win_prob` and `predictive_distribution`.**
  - Previous: every gate is MAE on the margin and total. Gaussian CRPS, the calibration slope and 90% coverage are diagnostics only.
  - Proposed: add two targets, scored on the home-win outcome and on the predictive distribution of the margin. F5 candidates must also pass non-regression on margin and total MAE, which they leave fixed by construction.
  - Primary metrics: log loss on the home-win outcome (`win_prob`); CRPS, or the ranked probability score over the margin (`predictive_distribution`). Brier is reported alongside.
  - Bounds: the logistic recalibration slope (outcome on `logit(p)`) must lie within a declared band, set from the P1 baseline before any F5 run (measured baseline 1.06 on FBS-vs-FBS games, 2023 to 2025, n = 2,264, so a provisional band of 0.85 to 1.15 is proposed); 90% interval coverage stays within the existing 0.87 to 0.93.
  - Population: regular-season FBS-vs-FBS games, with FCS-involved games reported separately, as for amendment 8. Comparator: Operational V5 with its stored sigma.
  - Resampling: season-week block bootstrap, two-sided 95% (primary), with game-level and team-clustered sensitivity, as in amendments 2 and 15.
  - Power disclosure (amendment 12) applies. Measured per-game paired SDs on 2023 to 2025: 0.033 (log loss) and 0.0115 (Brier) when only sigma changes, and 0.397 and 0.168 when `mu` changes. Minimum detectable effects at n = 2,998 are 0.0023 and 0.0008 for a sigma-only change, and 0.031 and 0.0135 for a `mu` change.
  - The 2026 holdout: a **separate Holm family** is proposed for the new targets (at most 3 finalists, as in amendment 14). This raises the total number of 2026 looks, which 2026 scoring has already partly used (weeks 0 to 6, amendment 7). Whether to use a separate family or share the existing one is an **owner decision**.
  - Inputs stay L1: market lines are never an input. P(cover) and P(over) against lines remain post-forecast L2 views only.
  - Why it loosens nothing: no existing threshold or population changes, and the new targets add gates without replacing any.
  - YAML (proposed diff only): `targets: [win_prob, predictive_distribution]`; `win_prob: {primary: log_loss, calibration_slope_band: [0.85, 1.15]}`; `predictive_distribution: {primary: crps, interval_90_coverage: [0.87, 0.93]}`; `holdout_finalists_probabilistic: {max_per_target: 3, multiplicity: holm, separate_family: proposed}`

### Amendment 2026-11-29 (owner approved amendment 18, refined)

Source: the drafted "Proposed amendment 18" above, [probabilistic modeling research](../../research/probabilistic-modeling-2026-11.md) and the [V6 research program](../../planning/v6-research-program.md), Section 10. The draft above stays as the draft record. Each item is previous state, revised state. No existing threshold changes; this adds targets and gates.

- **18. Probabilistic targets `win_prob` and `predictive_distribution`.**
  - Previous: every gate is MAE on the margin and total; CRPS, the calibration slope and 90% coverage are diagnostics.
  - Revised targets: `win_prob` (primary log loss; Brier reported) and `predictive_distribution` (primary CRPS; for a discrete-margin arm, CRPS over integer support, which equals the ranked probability score with unit bins). Margin and total MAE gates are unchanged, and every F5 candidate must pass margin and total MAE non-regression.
  - **Adoption rule (refined from the draft):** the two-sided 95% season-week block interval of the paired gain must exclude zero **and** the mean gain must be at least **0.0025 log loss** (`win_prob`) or **0.025 CRPS points** (`predictive_distribution`). Why: each floor sits at the sigma-only minimum detectable effect at n = 2,998 (probe P6(b)), so it blocks only gains below the detectable size, mirroring `mae_gain_min`. Game-level and team-clustered intervals remain sensitivity reports.
  - **Bounds:** recalibration slope within 0.85 to 1.15, set from the P1 baseline of 1.059 before any F5 run (a tighter band risks rejecting a calibrated model on single-season noise, about 750 games); 90% coverage within 0.87 to 0.93.
  - **Population:** regular-season FBS-vs-FBS is the headline, with FCS-involved games reported separately. Displaying FCS-involved win probabilities requires a separate FCS sigma and an FCS mean term first.
  - **2026 holdout:** a separate Holm family with at most **2 probabilistic finalists in total** across both new targets. F5-R (recalibration) is a measured null and is excluded as a finalist. This adds at most 2 looks to a holdout already partly used (amendment 7).
  - **Timing:** set before any F5 run and before any probabilistic 2026 residual is viewed. Inputs stay L1: market lines are never an input.
  - **Mirror:** `protocol.yaml` records these keys (additions only; `targets`, `adoption` and `holdout_finalists` are unchanged).

### Amendment 2026-12-20 (owner approved amendments 19 to 21)

Source: [V6 completion contract](../2026-12-20/v6-completion-contract.md). Each item is previous state, revised state. No numeric threshold changes. Existing amendments and recorded results are not edited. `protocol.yaml` mirrors these keys.

- **19. Phase F candidate freeze and confirmation rule.**
  - Previous: the finalist cap (amendment 14) and the probabilistic family (amendment 18) are registered; no candidates or decision rule are named.
  - Revised: the Phase F candidates are Operational V5 (comparator, the forecast served at each pre-week cutoff), the Phase D blend plus the E2 additive team-profile layer (stack), the Phase D blend, and finalist B on the blend (probability only; V5 uses its own forecast mean, and B uses the frozen blend mean). One Holm family (alpha 0.05) covers each point finalist against V5 on margin MAE and on total MAE. Gates: pooled weeks 0 to 4 not worse than V5 on margin and total, no target worse than V5 by more than 0.10, and the amendment 21 control conditions when operative. Coefficients and constants are fit through 2025 and hashed before any 2026 forecast exists. The claim covers the full 2026 regular season (weeks 0 to 15), FBS-vs-FBS. Missing football-input timing evidence for any week or input blocks confirmation; any reduced population requires a separate prospective amendment before any 2026 outcome is accessed. Confirmed-stack requires passing every gate on both targets and a team-score MAE gain over the blend with a lower bound above 0; otherwise a blend that passes every gate is confirmed; otherwise V5 is retained. A single-target pass is recorded as partial confirmation and V5 stays operational. A failed 2026 score ends that candidate. Both margin and total confirmation are required for full V6 point-forecast promotion eligibility. Confirmation is not production adoption.
  - Preserved: 2026 weeks 0 to 6 were scored on 2026-11-15 for the baseline, B1s, B3 and P1 to P4 (amendment 7); those candidates stay excluded and P3 keeps its 2027 forward test. V5's public 2026 record is disclosed as comparator exposure. The Phase F declaration records a lineage audit of shared components.
  - Why it is not a loosening: no threshold, interval method, cap or adoption block changes; it names candidates and fixes the decision rule before any 2026 candidate residual exists.
- **20. Descriptive reporting of registered outputs (clarifies amendment 17).**
  - Previous: amendment 17 logs every scoring run as a look and does not define the term.
  - Revised: a scoring run is any evaluation that fits, selects or tunes a model, evaluates a hypothesis or decision rule on outcomes, can change a disposition, or evaluates outcomes not previously registered. A descriptive readout is the deterministic summary of predictions and outcomes already registered in a ledger look (means, differences, shares and intervals by the registered method). It is not a scoring run if all of the following hold: (a) the table is declared and committed before it runs; (b) every input is verified against its registered SHA-256 and the readout reproduces the registered statistics it overlaps before reporting any new one; (c) it fits nothing and adds no model, threshold, hypothesis or comparison rule, and makes no decision; (d) it cannot change any disposition, candidate set or finalist; (e) it writes a receipt (inputs, code commit, output hashes, command) and an entry in the readout register, repeats byte-identically, and states that it was produced after the registered look. `report` recomputation is a readout under this clause.
  - Why it is not a loosening: no gate or threshold changes. The disclosure and reproducibility requirements are additional, and anything that evaluates a rule or a new hypothesis remains a look.
- **21. Claim-matched negative control for Phase F adoption claims (prospective; operative on a PASS receipt).**
  - Previous: amendment 16 requires each family to include a negative control and states that a family whose control clears the gate is not adoptable on that result. The development results (Phase D look 11, Phase E look 12, E2 look 13) were examined with controls that share the parent mean; they cleared the V5 gates, and adoption on those results stays blocked. That is unchanged.
  - Revised: for the Phase F adoption claim of a candidate against V5, the family's negative control is the deranged-increment control defined in the [completion contract](../2026-12-20/v6-completion-contract.md#task-3-synthetic-control-validation-outcome-blind): built from forecasts and V5 only, frozen and hashed before any 2026 outcome is loaded, 20 variants, scored as the mean of per-variant losses. The control clears if, on both margin and total, the paired 95% block lower bound of the V5-minus-control gain is above 0 and the weeks 0 to 4 gain is not below 0. A candidate is not adoptable on the 2026 result if the control clears on both targets, or if the candidate's gain over the control has a lower bound at or below 0 on either target. The original controls keep their registered results and are disclosed, not rerun. An adoption restriction on a development result does not by itself bar scoring a candidate once on the holdout; the 2026 result is a different result, tested by this control, and nothing makes a block permanent.
  - Operative only after a recorded validation receipt reading PASS under the pre-registered criteria. FAIL or INCONCLUSIVE (including insufficient simulation support or an undefined conditional rate) leaves amendment 21 inoperative, the original amendment 16 governs Phase F, and the control is not revised or retuned automatically.
  - **Status (2026-12-20): inoperative.** The one pre-registered validation run returned FAIL on the cross-variant spread criterion (receipt `claim-control-validation-ffc731a4c0db`; [results](../2026-12-20/v6-completion-contract.md#results-task-3-synthetic-control-validation)). The original amendment 16 governs Phase F. No revision or rerun is authorized; any further validation needs a new owner authorization.
  - Disclosure: this interpretation was developed after the development results, including look 13, were observed. It adds one control and one condition. Whether it is stricter or looser than the literal reading is not established, and no claim is made that it tightens the rules.
  - Multiplicity: the control conditions are conjunctive gates, spend no alpha and are not members of the Holm family.

### Amendment 2026-12-20 (owner approved amendment 22: Phase F population, claim limits and 2027 role)

Source: [V6 path to confirmation](../2026-12-20/v6-path-to-confirmation.md), owner decisions 1 to 4 of 2026-12-20. Each item is previous state, revised state. No numeric threshold changes. Existing amendments and recorded results are not edited. `protocol.yaml` mirrors these keys. **This amendment is registered before any 2026 outcome is accessed for any Phase F candidate.** Its repository commit is the commit that introduces this entry ("this commit"); the hash is established when the branch is merged.

- **22. Phase F population is 2026 Weeks 7 to 15; claim limits; 2027 role.** This is the separate prospective amendment that amendment 19 requires for a reduced population.
  - Previous: amendment 19 fixes the claim population as the full 2026 regular season (Weeks 0 to 15), FBS-vs-FBS, with the pooled Weeks 0 to 4 gate and the Weeks 0 to 4 condition in the amendment 21 "clears" definition.
  - Revised population: 2026 Weeks 7 to 15, **446 FBS-vs-FBS games**. Per-week counts for Weeks 7 to 15: 59, 56, 56, 62, 67, 66, 69, 10 and 1. Each of these nine weeks is recorded as verified, with dated evidence, in [`holdout-week-evidence-2026-12-20.json`](../2026-12-20/evidence/holdout-week-evidence-2026-12-20.json) (SHA-256 `2d0ec58aa60983096b3f24f91416d94d9c3680dbae855addf202bafab2563c7f`), whose inputs are [`r1-recovery-2026-12-20.json`](../2026-12-20/evidence/r1-recovery-2026-12-20.json); the R1 result entry in the [path-to-confirmation contract](../2026-12-20/v6-path-to-confirmation.md#r1-week-7-and-week-14-evidence-recovery) lists the proofs. Weeks 0 to 6 (329 games) are **excluded: their football-input timing is unrecovered and no recovery is attempted**. The requirement that missing football-input timing evidence blocks confirmation is unchanged; it is satisfied for the nine included weeks and applied to the seven excluded ones by excluding them.
  - Market coverage: Week 7 market quotes are uncovered (0 of 59 games lined) because all 610 original quote rows were captured after the cutoff and no earlier eligible quotes were recovered. No new rule is made. The existing rules apply: missing market coverage does not block (the [holdout readiness contract](../2026-11-12/05-holdout-replay-readiness.md), Week 7 resolution of 2026-11-24 and the coverage acceptance); market views are post-freeze L2 monitoring, never selection criteria (this protocol, Market data); any market comparison is reported only on identical game coverage (amendment 5), so a market-based comparison on 2026 would exclude Week 7 or be reported with and without it, and cannot be a gate.
  - Power disclosure (amendment 12), outcome-blind. Normal approximation from development-block standard errors scaled to n, assuming development effects carry over unchanged. **This is optimistic**: after 13 looks the selected effects are expected to shrink on new data.

    | Population (games) | Margin vs V5: stack / blend | Total vs V5 | Stack beats blend on team score |
    |---|---|---|---|
    | Full 2026, Weeks 0 to 15 (775) | about 0.50 to 0.60 / 0.45 to 0.55 | at least 0.95 | about 0.85 |
    | 2026 Weeks 7 to 15 (446), this population | about 0.25 to 0.35 / 0.30 to 0.40 | about 0.85 to 0.95 | about 0.50 |
    | 2026 Weeks 7 to 15 plus full 2027 (about 1,220) | about 0.65 to 0.75 | about 1 | about 0.95 |

    Total is well powered; margin is underpowered in any single season. **The most likely outcome on Weeks 7 to 15 is partial confirmation (total only).** The 2026 score is not expected to settle margin or the stack's team-score gain over the blend.
  - Claim limits: **no Weeks 0 to 4 or early-season claim is made on 2026.** The pooled Weeks 0 to 4 gate of amendment 19 is not evaluated on 2026; it moves to the 2027 forward test. No claim is made that the early-week stability seen in development carries to 2026.
  - 2027 role: for a candidate that is partially confirmed on 2026, the 2027 forward test supplies the early-week gate and the margin test. 2027 results are reported separately; **2026 and 2027 are not pooled.** The 2027 test's own registration (candidates, hypotheses, gates) is a later amendment before any 2027 outcome is accessed.
  - Revised "clears" definition (amendment 21, applied to 2026): the control clears if, on both margin and total, the paired 95% block lower bound of the V5-minus-control gain is above 0. The weeks 0 to 4 condition ("the weeks 0 to 4 gain is not below 0") is removed for 2026 and nothing replaces it. No other part of the definition changes; the candidate-beats-control condition is unchanged.
  - Revised gates on 2026: amendment 19's gates apply to the 446-game population without the pooled Weeks 0 to 4 gate: no target worse than V5 by more than 0.10, and the amendment 21 control conditions when operative. The Holm family, targets, intervals, confirmation rule (confirmed-stack, confirmed blend, partial, V5 retained) and promotion rule are unchanged.
  - Weeks 0 to 6 exposure disclosure. What the existing documents support, and no more: (a) on 2026-11-15, under amendment 7, Weeks 0 to 6 (329 FBS-vs-FBS games) were scored with zero offsets for the baseline, B1s, B3 and P1 to P4; those candidates stay excluded as finalists and P3 keeps its 2027 forward test; (b) Operational V5's public 2026 record is a known exposure for the comparator; (c) no 2026 outcome had been seen by the blend, the additive layer or finalist B when this amendment was written, and coefficients and constants are fit through 2025 and hashed before any 2026 forecast exists (amendment 19); (d) Weeks 0 to 6 have no pre-cutoff manifest, every pinned input comes from manifest `w7_v1` or later (stamped 2026-10-11 or after), which is why they are not recovered; (e) the project's status history records Weeks 0 to 3 of the V5 record as verified replay rather than live forecasts, and Week 5 as a live forecast; this amendment does not assert more about how V5's Weeks 0 to 6 record was produced, and in particular does not claim that Weeks 0 to 4 were or were not forecast in real time, because the documents reviewed do not settle it. Excluding Weeks 0 to 6 removes these exposures from the Phase F population but not from the candidates' history.
  - Interpretations made after the gap was seen (disclosed; each can be reversed by the owner):
    1. **Verification-only ruling on `score_reconciliation_exceptions.json`.** Eleven repository files read the file or its pin; nine are verification gates or tests (gates, pin integrity, pin copy, writer, timing inventory), and two are not gates: `scripts/analysis/audit_v5_ratings.py` (an after-the-fact audit) and `scripts/research/run_score_attribution_investigation.py` (a descriptive report); neither feeds a forecast. The ruling's rationale is that an input that carries no forecast information is not subject to a forecast-input timing requirement. The owner can reverse it. If reversed, Weeks 7 and 14 are excluded and the population is **377 games**.
    2. **Week 7 manifest stamp as provenance.** The Week 7 manifest was stamped 2026-10-14T14:42Z, after the 2026-10-13T18:00Z cutoff. It records hash pins and cutoffs, not forecast information; every pinned input is proven on its own, as the 2026-11-24 Week 7 resolution requires.
    3. **Week 7 venues equivalence.** An earlier pre-cutoff `venues` version (2026-08-11) matches the pinned version on every column any code reads. The rows are **not byte-identical**: the pinned version has an extra populated `constructionYear` column, read only by the ingester.
  - Governance gap: the `phase_f` block of `protocol.yaml` declares no negative control, and amendment 21 is not operative (inoperative since the 2026-12-20 validation FAIL). **Amendment 16 governs Phase F.** One final pre-registered control validation (v2), run once after this amendment under its own pre-registration commit, will address the gap; its criteria are not specified here (see the contract). Amendment 21 becomes operative only on a PASS receipt; otherwise amendment 16 stays in force and the decision returns to the owner before any declaration.
  - Why it is not a loosening: it fixes, before any outcome, a smaller population, the claims that population can support and a disclosure of its weaknesses. It removes the Weeks 0 to 4 gate from 2026 only because that gate cannot be evaluated there, and carries it to 2027 rather than dropping it. It adds no new test of candidate performance and relaxes no threshold.

### Amendment 2026-12-20 (owner approved amendment 23: Phase F controls, population correction)

Source: [Task 5b control freeze](../2026-12-20/v6-task5b-controls.md) and the [Task 5b forecasts note](../2026-12-20/v6-task5b-forecasts.md). Each item is previous state, revised state. No numeric threshold changes. Existing amendments, including amendment 22's recorded counts, are not edited. `protocol.yaml` mirrors these keys (`phase_f_controls`, `phase_f_population_correction`). **Registered before any 2026 forecast is generated and before any 2026 outcome is accessed for any Phase F candidate.** Amendment 21 stays inoperative (control validation v2 FAIL), so the literal amendment 16 governs.

- **23. Phase F controls (literal amendment 16) and the corrected population.**
  - Previous: amendment 16 requires each family to include a negative control run through the same procedure and bars adoption of a family whose control clears the gate; `phase_f` names no control. Amendment 22 records 446 games (59, 56, 56, 62, 67, 66, 69, 10, 1).
  - Revised, registered control: **only `blend_pa_v5`** (0.5 * p_a + 0.5 * V5, where p_a is the F3-A fit on placebo-shuffled ppp), controlling the blend. It passes strict point-in-time eligibility (its shuffle moves values only among teams of one season-week cutoff) and reproduces its development result at zero gap. Its fit through 2025 is frozen and hashed in the control-fit manifest (SHA-256 `c52287d163024494ebb444461cd89c5e895d761195b431d242ad12782a883d2b`, code commit `1a7636a9a9efe7ab4ce188482cc67cdcdd680027`), separate from the candidate fits (manifest SHA-256 `68867e9c379cd601be29e371979864bf79b7b646bb0b19ccd50e796c1e6a216e`), before any 2026 forecast.
  - **"Clears the gate"** (blend family): the control, substituted for the blend in the same Holm family (alpha 0.05 over the stack and the control, each on margin and on total), passes the blend's 2026 V5 gate on a target: the same Holm-adjusted test (adjusted p <= 0.05 and the 95% block lower bound > 0) and the 0.10 not-worse gate, a pooled MAE difference (V5 pooled MAE minus control pooled MAE is not below -0.10). If the control clears on any target, the blend is not adoptable: `amendment_16_blocks_adoption = bool(cleared)`. Confirmation labels are still reported. For the probability family the amendment 18 floors, the slope band and the coverage band would apply, but no probability control is registered (below).
  - **Not registered, ineligible:** `add_plc` and `B_perm`, under strict point-in-time eligibility (no input after the recipient's cutoff; future-week inputs are inadmissible even without score information). `B_perm` permutes (g, sigma) across the whole season: on the 2026 machinery order, 182 of 446 games (40.8%) receive a later week's input (Week 7: 51 of 59). `add_plc`: Week 15 (1 game, 2 rows) is below the 4-row stratum minimum and merges with Week 14, so 74 Week 14 row assignments across the 20 variants take a Week 15 donor identity; the donor identity could be future information and cannot be proven known at the recipient's cutoff. Their frozen fits stay in the control-fit manifest as development evidence only; they are not forecast on 2026, and the `B_perm` versus B comparison is not run. No control is redesigned.
  - **Families without an eligible control (stack, B):** the candidate-versus-V5 results are reported descriptively under the existing gates and labeled "reported, not adoptable". Adoption restrictions are unchanged. A future control needs a new prospective amendment and an unseen population.
  - Decision rules, unchanged and restated: a hypothesis passes when its Holm-adjusted p <= 0.05 and its lower bound > 0; the 0.10 gate is a pooled MAE difference; literal amendment 19: if the stack passes both targets but does not beat the blend on team-score MAE and the blend fails, V5 is retained and the stack result is descriptive.
  - **Population correction (prospective; amendment 22's record is unchanged):** the Phase F population is **445** FBS-vs-FBS games, Weeks 7 to 15: 59, 56, 56, 62, 67, 66, 69, 9 and 1. Game 401874049 (Mountain West Championship, New Mexico v North Dakota State) is excluded under strict point-in-time eligibility: it is absent from Week 14's pre-cutoff schedule (it first appears in the Week 15 revision's schedule), so Operational V5 could not have forecast it at Week 14's cutoff. The 446 of amendment 22 was read from the pinned final-close schedule. Every population-dependent count in the Phase F machinery uses 445 from this amendment on.
  - **Earlier-week results feeding later weeks' inputs** (Week W inputs use final scores of Weeks before W, available before W's cutoff) are permitted, as Operational V5 and R0 use them. Results of Week W or later are never read.
  - **R0 verification limitation:** the 2026 R0 team points were verified only against synthetic fixtures; no pinned 2026 R0 file exists. The 2015 to 2025 chain state and the Week W fit on earlier-week finals follow the registered builder; this is disclosed, not remedied.
  - **Neutral-site handling (checked):** the registered forecasting convention is the flag of the games source: R0 and the F3 builders take `neutral` from the pinned neutral-site stage for 2015 to 2025 (the lake `neutral_site` flag, a second source only as fallback) and set no home role at a neutral game; Operational V5 applies no neutral-site rule. The 2026 inputs use the week's own pre-cutoff schedule `neutral_site` column, the same upstream flag. For the 445 games the flag has no missing value and equals the final-close schedule's for every game (9 neutral games in the 446). No convention differs.
  - Disclosures: (1) the controls were chosen after development results were seen; (2) `blend_pa_v5` shares half its mean (0.5 * V5) with the blend, so it probably clears whenever the blend does, making the blend probably not adoptable on this result; (3) `add_plc` and `B_perm` are ineligible as above, so the stack and B have no control; (4) B's frozen fit has b2 = 0, so its scale depends only on g.
  - Why it is not a loosening: it fixes the control, the reading of amendment 16 and the corrected population before any 2026 forecast or outcome, adds no test of candidate performance, and keeps every adoption restriction.

### Amendment 2026-12-21 (owner approved amendment 24: Phase F served-forecast comparator and evidence tiers)

Source: the [provenance and identity remediation contract](../2026-12-21/v6-provenance-identity-remediation-contract.md). No numeric threshold changes. The 445-game population, thresholds and candidate definitions are unchanged. `protocol.yaml` mirrors the clause in its `phase_f_comparator` block, bound by SHA-256 of the clause text and of both files. **Registered before any 2026 outcome is read for any Phase F candidate.**

- **24. Comparator and evidence tiers.**
  - Previous: Phase F compares candidates with Operational V5 as served; the served forecast per game is not defined.
  - Revised: the clause below is the rule. Its canonical text is the text between the clause markers, trailing whitespace stripped per line, LF line endings, surrounding blank lines removed.

<!-- amendment-24-clause:start -->
**Comparator rule (deterministic, outcome-free).** For each game, `comparator(game)` is the Production release active at the first kickoff of the game's week, when one exists. When none exists (partial coverage), it is the Production release active at the game's own kickoff, when one exists. Otherwise the game is `UNCOVERED`. Activation times come only from the Production `season_release_history` timestamps and kickoff times from the pinned schedule. Rollbacks count as activations, and any kickoff inside a rollback window is listed by game id. An `UNCOVERED` game stays in the population, has no exception, and blocks the declaration until its served forecast is evidenced.

**Evidence tiers.** Tier 1: retained Production prediction rows whose recomputed digest equals the registered digest. Tier 2: a retained digest-verified equivalent of the Production rows. Tier 3: an outcome-blind rebuild whose recomputed digest equals the registered digest. Tier 4 (reconstruction without a digest match), metadata only and `UNCOVERED` do not prove served-forecast parity and permit no exception: the gate passes only when all 445 games are tiers 1 to 3.
<!-- amendment-24-clause:end -->

  - Application: Week 7 has no release active at its first kickoff (2026-10-13 23:00 UTC precedes the first retained Production activation, `d0272a48`, 2026-10-15 02:09:01 UTC), so the rule falls through to own-kickoff: the 55 Week 7 games kicking off at or after that activation qualify under `d0272a48`; the four earlier games (ids `401871053`, `401871054`, `401871067`, `401871068`) are `UNCOVERED`. Weeks 8 to 14 use the first-kickoff rule (own-kickoff differs for no game). Week 15 stays unresolved until the Production history is read.
  - Disclosures: (1) the one Week 15 game's final score was exposed accidentally on 2026-12-21 after the 2026-12-13 score-line commit; amendments 22 and 23 (2026-12-20) and the forecast freeze (2026-12-20) preceded it, and no performance quantity was computed; (2) Week 6 final scores and a 166-157-6 record appeared in two session-log lines printed on 2026-12-21; Weeks 0 to 6 are outside the 445-game population and were already disclosed as exposed (amendment 22), and no Week 7 to 15 result was seen.
  - Why it is not a loosening: the comparator is fixed from activation timestamps and kickoff times alone, before any outcome is read, and no tier admits an unverified forecast.

### Amendment 2026-12-27 (owner approved amendment 25: Phase F equal-information evaluation)

Source: [V6 evaluation methodology contract](../2026-12-26/v6-evaluation-methodology.md) (owner decisions A and B) and [feasibility audit](../2026-12-26/v6-feasibility-audit.md). Each item is previous state, revised state. No numeric threshold changes. Earlier amendment text is not edited. `protocol.yaml` mirrors the clause in its `phase_f_equal_information` block.

- **25. Research question and comparator.**
  - Previous: amendment 19 names the comparator as Operational V5 as served at each pre-week cutoff, and amendment 24 requires tier 1 to 3 served-forecast evidence for all 445 games before any declaration. No rule says what happens when an execution fails after it has started.
  - Revised: the clause below registers a separate, equal-information evaluation and governs it. Its canonical text is the text between the clause markers, trailing whitespace stripped per line, LF line endings, surrounding blank lines removed.
  - Why the evidence requirement changed: the outcome-free served-parity gate failed (189 of 445 games proven) and two Week 7 games were never served, so amendment 24's requirement cannot be met on this population. The change was made after that failure was seen. It relaxes an evidence requirement and is recorded as a relaxation. It changes no threshold.

<!-- amendment-25-clause:start -->
**Question.** Given the same point-in-time information, does a frozen V6 candidate forecast the 2026 population better than Operational V5?

**Two evaluations.** This evaluation is not a new way of passing amendment 24's. Amendment 24, its clause, its `protocol.yaml` block, its evidence requirements and its blocked state are unchanged: it is not withdrawn, satisfied or reinterpreted. Its comparator rule, tiers and gate, and the "as served" wording of amendment 19, do not govern this evaluation. The two evaluations share the frozen candidates and the population. Equality of this comparator with V5 as served is demonstrated for 189 games and unverified for the other 256, where the published comparator could differ. A later as-served run could add publication evidence but would not be an independent statistical test. The unregistered drafts numbered 25 to 28, including the 443-game mask and the draft text in the methodology contract, are dropped and have no force.

**Precedence.** This clause restates the earlier rules as they are in force after these intentional supersessions, which are not conflicts: amendment 22 replaced amendment 19's full-season population and Weeks 0 to 4 gate; amendment 23 replaced amendment 22's 446 games with 445 and named the only control; amendment 21 is inoperative, so amendment 16 governs controls. If a restatement here differs in any other way from amendment 16, 17, 18, 19, 20, 22 or 23, nothing is scored until a further amendment resolves the difference.

**Comparator.** For each game, Operational V5 computed from the inputs pinned for the game's week at that week's registered pre-week cutoff, in the pre-cutoff schedule's home and away orientation. It is the V5 column of the frozen forecast set. Its home-win probability is the Gaussian of its forecast margin with its stored sigma. No served release, publication evidence or served-parity gate is required. Served-row equality is a descriptive audit.

**Frozen forecasts.**
- Game forecast file: `5f9fc3f627aff60b537e50497a80eaee185164436c00469c90a322a6708a2f72`
- Team forecast file: `a14b4e58770491dfc50789d029ead751d7b7432c8fa4f2462eb4f225a20bcb02`
- Forecast manifest: `090f2df2d2f731178d67b8e434a42654da07b8b6bd666a6fa2687e4bb299f684`
- Inputs manifest: `edda1b11ec658686e6850511fb85fcb28e58023a77f253f85c1ad8117a3965af`
- Candidate fit manifest: `68867e9c379cd601be29e371979864bf79b7b646bb0b19ccd50e796c1e6a216e`
- Control fit manifest: `c52287d163024494ebb444461cd89c5e895d761195b431d242ad12782a883d2b`

No forecast, fit or input is regenerated or replaced for this evaluation. A file that does not match its hash refuses.

**Population.** 445 FBS-vs-FBS games, 2026 Weeks 7 to 15, per week 59, 56, 56, 62, 67, 66, 69, 9 and 1. Game `401874049` stays excluded (absent from the Week 14 pre-cutoff schedule). No game is added or removed and there is no reduced-population fallback.

**Input timing and lineage (preserved from amendment 19).** Missing football-input timing evidence for any included week or input blocks confirmation. A reduced population needs a separate prospective amendment on amendment 19's terms. The timing evidence for Weeks 7 to 15 is `holdout-week-evidence-2026-12-20.json` (SHA-256 `2d0ec58aa60983096b3f24f91416d94d9c3680dbae855addf202bafab2563c7f`). The declaration records a lineage audit of the shared components.

**Candidates and control.** All are per team row; margin is home minus away and total is home plus away.
- Blend: 0.5 * F3-A + 0.5 * V5.
- Stack: the blend plus the frozen E2 additive team-profile adjustment.
- B: probability only. A Gaussian with the blend's margin as its mean and the frozen variable scale (the frozen fit has b2 = 0, so the scale depends on g only).
- Control `blend_pa_v5`: 0.5 * p_a + 0.5 * V5, where p_a is the F3-A fit on placebo-shuffled points per possession (ppp). Offense and defense ppp values move jointly among active FBS teams within each season-week cutoff, within observed-unit groups; weights, exposure and missingness stay with the recipient. It controls the blend only. The stack and B have no eligible control.
- Shared components: V5 is the comparator, half of the blend and of the control, and the base of the stack and B. The R0 ratings chain is inside F3-A and p_a. The baseline, B1s, B3 and P1 to P4, whose Weeks 0 to 6 were scored on 2026-11-15, are not finalists.
- Development seasons are 2015 to 2019 and 2021 to 2025; 2020 is excluded. The frozen fits train on 2018, 2019 and 2021 to 2025.

**Point decision rules (unchanged).**
- Gain is the V5 absolute error minus the candidate's, averaged over games, for margin and total separately. Intervals are two-sided 95% paired season-week block bootstrap (2,000 replicates, seed 20260928).
- One Holm family, alpha 0.05: stack and blend, each on margin and total. For the control decision, the control replaces the blend in a family with the stack.
- A hypothesis passes when its Holm-adjusted p is at most 0.05 and its 95% lower bound is above 0.
- A candidate, or the control, passes a target only if that hypothesis passes and neither target's pooled MAE is worse than V5's by more than 0.10. No Weeks 0 to 4 gate is evaluated on 2026.
- The stack beats the blend when the 95% lower bound of the blend-minus-stack team-score MAE (per game, mean of the two team rows) is above 0.
- Label, in this order of precedence: `confirmed_stack` (stack passes both targets and beats the blend); `confirmed_blend` (blend passes both targets); `v5_retained_stack_descriptive` (stack passes both targets without beating the blend and the blend fails); `partial_confirmation` (a candidate passes one target only); `unsuccessful`.

**Probability decision rules (unchanged).** B against V5 on home-win log loss and on margin CRPS, a separate Holm family of exactly those two hypotheses, alpha 0.05, each with a 95% block lower bound above 0 and a mean gain of at least 0.0025 log loss and 0.025 CRPS points. B passes only if both pass, the recalibration slope is within 0.85 to 1.15, 90% interval coverage is within 0.87 to 0.93, and the blend mean is not worse than V5 on margin or total MAE by more than 1e-9 overall or by more than 0.10 (plus 1e-9) in any season. B is informational only if the label is `confirmed_stack`.

**Control and adoption (unchanged).** The control clears if it passes either target under the same candidate-level gate; the blend is then not adoptable. The blend is eligible only if `confirmed_blend` and the control clears no target. The stack and B are reported and not adoptable. Confirmation is not adoption: full promotion needs margin and total confirmation and a separately approved promotion contract, and Operational V5 stays operational until then. The control shares half its mean with the blend, so it will probably clear if the blend does; under the candidate-level gate it can clear less often than under a per-target gate.

**Rule provenance.**
- Registered in earlier amendments: the separate probabilistic Holm family, the gain floors, the slope and coverage bands and the requirement of margin and total MAE non-regression (amendment 18); B as a probability-only finalist and the 0.10 limit (amendment 19); the control's test and the pooled-difference reading of 0.10 (amendment 23).
- Existing pre-evaluation implementation semantics, registered here for the first time: B's family holding exactly its two hypotheses, and B requiring both (code of 2026-12-20, commit `a1f91bb9`); the definition of MAE non-regression with its 1e-9 tolerance (tolerance from the Phase E code of 2026-12-18, commit `6194e622`; applied to Phase F on 2026-12-21, commit `f02c34d4`); the candidate-level application of the 0.10 gate, including to the control (2026-12-21, commit `f02c34d4`).
- None was selected using a Phase F candidate result, because none had been computed. The 2026-12-21 changes followed the forecast freeze, and their order relative to that day's incumbent-only exposures is not established.

**Outcomes and alignment.** Outcomes are official final scores as published, from one hash-pinned final-close finals object and its same-revision schedule, both named in the committed declaration before any scoring. The score-reconciliation exceptions file is not read. Games are aligned by stable team id to the declared pre-cutoff orientation; a swapped pair is reoriented and listed, and any other difference refuses. Neutral-site games keep the pre-cutoff orientation. Later provider corrections are appended as notes and never rescored.

**Market.** Lines are not an input, gate or selection criterion. A missing line affects betting-evaluation eligibility only. Any market comparison is a later descriptive table on identically covered games, with cutoff-time and closing lines separate; Week 7 is excluded from it or shown both ways.

**Reported, deciding nothing.** Game-level intervals, team-clustered intervals for totals, SPA and MCS.

**Descriptive readouts (amendment 20).** Each table below is a readout only if all of these hold: (a) it is declared and committed before it runs; (b) every input is verified against its registered SHA-256, and the readout reproduces the registered statistics it overlaps before reporting any new one; (c) it fits nothing, adds no model, threshold, hypothesis or comparison rule, and makes no decision; (d) it cannot change any disposition, candidate set or finalist; (e) it writes a receipt (inputs, code commit, output hashes, command) and an entry in the readout register, repeats byte-identically, and states that it was produced after the registered look. Otherwise it is a scoring run. Each shows, per candidate and control and per target, the game count, season-week block count, both MAEs and the mean gain.

| Table | Games | Interval |
|---|---|---|
| V5 verified as served: 111 games in `served-parity-gate-v2-2026-12-21.json` (SHA-256 `0d753a823f19defac9fe61ba8f235c888c9e0287f61cf0a8f28b8ef99dfc34c0`) plus 69 Week 13 and 9 Week 14 games in `week14-parity-audit-2026-12-21.json` (SHA-256 `bd4aa1b90ca031eed7e4b0694101e0b2e80d7646a05e629356a4cc766c6db5d2`) | 189 | registered 95% block |
| Without games `401871053`, `401871054`, `401871067`, `401871068` | 441 | registered 95% block |
| Without neutral-site games (declared `neutral_site` flag) | 436 | registered 95% block |
| Neutral-site games only (Week 9: 2, Week 10: 1, Week 14: 5, Week 15: 1), MAEs to one decimal | 9 | none |
| Each week separately | Week 7: 59; Week 8: 56; Week 9: 56; Week 10: 62; Week 11: 67; Week 12: 66; Week 13: 69; Week 14: 9; Week 15: 1 | none |

**What the result can support.** It is point-in-time historical evidence of comparative predictive ability. It is not blind or prospective evidence: the candidates were designed after these games were played. It is not evidence of what was published: the public record is unverified against this comparator for 256 games (251 in Weeks 9 to 12, four in Week 7 and the Week 15 game). No early-season claim is made, and 2026 and 2027 results are not pooled.

**Known limitations.** Intervals rest on nine season-week blocks and may be too narrow. Margin power is about 0.25 to 0.40 and total power about 0.85 to 0.95, both optimistic. V5 has no neutral-site rule, so its forecast at a neutral game depends on the listed home team. The 2026 R0 values were verified only against synthetic fixtures. Week 7 is weaker: four of its games have no V5 forecast in the retained release chain and its manifest was stamped after its cutoff. Input timing for Weeks 7 and 14 depends on the owner's ruling on the score-exceptions file (amendment 22).

**Known and documented exposures before registration.** This amendment is not registered before any 2026 outcome was accessed, and makes no such claim. The list holds the exposures known and documented at registration; it does not claim that no other exists. None can be undone.
1. The results of 2026 games are public, and V5's public 2026 record, including a final regular-season spread and total record, covers games in this population. No blinding of the owner or of assisting agents to results is claimed.
2. On 2026-11-15, Weeks 0 to 6 were scored for the baseline, B1s, B3 and P1 to P4 (amendment 7).
3. The builds of the frozen inputs read final scores of earlier weeks, including Weeks 7 to 14, as permitted point-in-time inputs to later weeks (amendment 23).
4. On 2026-12-21, two printed session-log lines showed Week 6 final scores and a cumulative V5 record (amendment 24).
5. On 2026-12-21, a search of the status page printed the final score of the Week 15 game, which is one of the 445, V5's final regular-season spread and total record and cumulative records through Weeks 8 to 10 (amendment 24 and the Phase F readiness review). The same lines were in scope of the 2026-12-25 strategic review.
6. On 2026-12-26, against the research restrictions, the nine weekly schedule pins, which carry earlier weeks' scores, were downloaded in full from Preview R2 in two runs with credentials loaded from `.env`, the second after remote operations had been ruled out. This included the Weeks 9 to 12 pins listed for sealed handling. Only identity columns were decoded; no score was decoded, printed or inspected (feasibility audit).
7. The candidates and control were chosen after development results had been seen, and the question was changed after the served-parity gate was seen to fail.

Items 4 to 6 followed the 2026-12-20 forecast freeze and changed no frozen file. The committed evidence records no Phase F evaluation: at the 2026-12-26 feasibility audit the ledger held 13 looks, none for Phase F, and no Phase F result directory existed.

**One-time evaluation.** Three things are distinct:
- An **outcome retrieval** is any download or read of an object holding a population game's score, whether or not a score column is decoded. It is recorded. By itself it is neither an attempt nor a look.
- An **execution attempt** starts when the create-once started marker is written, before any score is decoded.
- A **statistical look** is a scoring run as amendment 20 defines it, logged under amendment 17. The ledger entry is written before scores are decoded, so an entry alone does not show that a result was computed.

Rules:
1. Phase F produces one result. A refusal before the started marker spends nothing.
2. A failure after the started marker spends the evaluation unless the owner approves a recovery under rules 4 to 8.
3. A computed result is final, whether it was stored, displayed, used or lost, and even if partial. A disappointing, unexpected or disputed result, a lost result, or a later score correction never permits a rerun. A stored result with a missing receipt is reported from the stored bytes without re-evaluating.
4. A recovery requires affirmative evidence that no evaluation statistic, forecast-versus-outcome comparison, gain, interval, p-value, classification or other decision-relevant result was computed, exposed, persisted, transmitted or used, and that no population score was displayed, saved, transmitted or inspected. A missing result file is not that evidence. The evidence includes the complete captured process output, the storage listing and the point in the code where execution stopped. Uncertainty consumes the attempt.
5. Forecasts, fits, inputs, population, hypotheses, thresholds, outcome pins, alignment and decision rules are unchanged. A failure that cannot be corrected without changing one of them is not recoverable.
6. A recovery needs a separate written owner authorization naming the failed attempt, an independent review by someone who wrote neither the failed code nor the fix, and a committed code change limited to the defect. The earlier scoring authorization does not carry over.
7. Every attempt marker, ledger entry, receipt and log is preserved. None is deleted, replaced or renumbered; a recovery writes new records beside them.
8. At most one recovery is permitted, and it is a scoring run under amendment 17 that takes the next cumulative look count and refers to the failed attempt. If the failure came before the original ledger append, the failed attempt has a marker and no entry, none is added for it afterwards, and the recovery takes the count the attempt would have taken. If the failure came after the append, the original entry stays and the recovery takes the following count. The report states the count and the failed attempt. A failed recovery spends the evaluation.
9. This amendment grants no retry authority. "A failed 2026 score ends that candidate" (amendment 19) refers to a computed result, not to an execution that produced none. With no result there is no label and V5 stays operational.
<!-- amendment-25-clause:end -->
