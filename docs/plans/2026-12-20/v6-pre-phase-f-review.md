# V6 pre-Phase F scientific review and remaining-work plan

- **Status:** Draft. The review is complete and persisted. Owner decisions D1, D4 and D5 are approved, D2 and D3 are approved in part, D6 and D7 are deferred, and the contracts C1–C5 are proposals. Nothing here is executable.
- **Created:** 2026-12-20
- **Planner:** Sol
- **Approval source:** Owner, 2026-12-20: approval to persist this review with decisions D1–D7 as recorded in [Owner decisions](#owner-decisions-and-status-of-every-recommendation) and the five refinements incorporated below. This is not approval of any contract, protocol amendment, 2026 data access or scoring.
- **Implementation log:** `session_logs/2026-12-20/05-v6-pre-phase-f-review.md`
- **Commit policy:** Separate documentation plan commit on `connor/v6-pre-phase-f-review`, integrated into local `dev`. No push.

## Goal and acceptance

Establish, from existing authorized evidence only, the strongest defensible V6 architecture and exactly what remains before independent confirmation (Phase F). This review authorizes investigation and documentation. It does not authorize 2026 data access, scoring, a ledger look, a rerun or modification of look 13, a change to any frozen artifact, the binding protocol or its YAML, model code or production behavior, or a push.

Done when this review, its session log and the plans index row are committed locally and integrated into `dev`, strict documentation validation passes and the ledger still holds 13 looks.

## Baseline and constraints

- `dev` at `51a8ce99` (look 13 results). Ledger: 13 looks, one in `v6_e2_matchup_interaction`, run `e2-look13-scoring-ecf6be53c35c`, commit `ecf6be53`. Gemini's `infra/n1b-r2-release-archive` worktree was not touched.
- All development evidence covers 2,998 FBS-vs-FBS regular-season games, 2022–2025, and is **exploratory**: every season was examined before, so none of it is independent confirmation.
- **2026 is not a clean holdout.** On 2026-11-15, under owner approval, Weeks 0–6 were scored with zero offsets for the baseline and candidates B1s, B3 and P1–P4 (329 FBS-vs-FBS games; protocol amendment 7). Finalists exclude those candidates, and P3 keeps its separate 2027 forward test. Operational V5's public 2026 record is also a known exposure for the comparator. No 2026 outcome has been seen by the blend, the additive layer or finalist B (Phase E records this for the blend and B; look 13 did not read 2026).
- Binding sources: the [research protocol](../2026-11-12/02-offseason-research-protocol.md) and `conf/research/offseason_2027/protocol.yaml`, the [research completion program](../2026-12-14/v6-research-completion.md) and the [holdout readiness contract](../2026-11-12/05-holdout-replay-readiness.md). All are unchanged by this review.

## 1. Consolidated scorecard

**Label key.** **M** is measured and registered. **D** is derived by arithmetic from M values on the same games. **P** is a proxy: an indirect estimate that is not a measurement of the additive candidate. **—** is not evaluated. Proxy values carry no intervals and are not evidence about the additive candidate. MAE is in points; lower is better.

### 1.1 Directly measured and registered (M)

| Model | Team MAE | Margin MAE | Total MAE | Weeks ≤ 4 team / margin / total | Seasons |
|---|---|---|---|---|---|
| V5 (operational) | 9.586 | 13.345 | 13.490 | 9.922 / 14.546 / 13.252 | reference |
| F3-A | 9.359 | 13.304 | 12.870 | 10.080 / 15.168 / 12.935, worse than V5 | Fails the season gate: 2025 margin 0.121 worse than V5 |
| Phase D blend ½(F3-A + V5) | 9.303 | 13.096 | 12.932 | 9.776 / 14.341 / 12.929 | Better than V5 in every season on all three targets |

Blend minus V5 by season (team / margin / total): 2022 −0.301 / −0.206 / −0.808; 2023 −0.321 / −0.343 / −0.608; 2024 −0.230 / −0.192 / −0.383; 2025 −0.278 / −0.255 / −0.438.

Gains over V5 with block 95% intervals (positive favors the candidate): blend team +0.282 [0.211, 0.345], margin +0.249 [0.133, 0.361], total +0.557 [0.432, 0.678].

Probabilistic, on the blend mean (Phase E, look 12): finalist B CRPS gain over V5 +0.209 [0.130, 0.281], recalibration slope 1.137 (band 0.85–1.15), 90% coverage 0.911. V5's stored-sigma Gaussian has slope 1.022 and coverage 0.924. B's gain over the constant-scale arm A is 0.0103, close to the observed minimum detectable effect (0.0107).

### 1.2 Directly measured for the additive layer (look 13, M)

Look 13 registered **gains only**, not absolute MAE.

| Quantity | Value |
|---|---|
| `H_add` team-score gain over the blend | +0.0870, block 95% [0.0576, 0.1161], Holm-adjusted p 0.0020, class Above δ = 0.03 |
| `H_add` by season, minimum gain | team +0.0430, margin +0.0097, total −0.0247 |
| `H_add` weeks ≤ 4 gain | team +0.1119, margin +0.1965, total +0.0299 |
| `add_placebo` (20 shuffled-input fits, mean of losses) vs the real layer | +0.0889 [0.0592, 0.1180] |
| `H_int` (interaction over additive) | −0.0004 [−0.0047, 0.0036], class Below δ; interaction closed this cycle |
| Fitted movement of the additive layer | RMS 1.205 team points per team-game (a size of adjustment, not an accuracy measure) |

The team-score MAE of the additive layer is a **derived (D)** value: blend 9.303 − 0.0870 ≈ 9.216, exact because both arms score the same games and gains are per-game differences. The same arithmetic gives its gain over V5 on team score: 0.282 + 0.087 ≈ 0.369, and its season and early-week team gains over V5 as the sum of the registered blend gain and registered `H_add` gain for that slice.

### 1.3 Proxy estimates and gaps (P and —)

- Additive-model **margin and total MAE and pooled gains** are not registered. The registered `int_plc` Amendment 16 record (margin +0.308, total +0.633 over V5) contains the real additive layer plus a shuffled interaction and so suggests, but does not measure, the additive model's levels. Treat these as **P** and do not read them as results for the actual candidate. They carry no intervals here.
- Absolute MAE for the additive and interaction arms, by season and early weeks, on all three targets: **not reported** in the look 13 outputs. See [section 7](#7-direct-descriptive-scorecard-of-the-frozen-look-13-predictions).
- Probabilistic performance of the additive mean, F3-A's probabilistic performance, win-probability reliability beyond the Phase E summary, and any result outside 2022–2025: **—**.

### 1.4 Reading the scorecard

- The blend's gain over V5 is large, stable across seasons and early weeks, and has a known weakness: it is shared with its own shuffled-possession control (see section 3).
- The additive layer's measured increment is modest in size (about 0.9% of the blend's team-score MAE) and is exploratory.
- The blend is 0.093 worse than R0 on total MAE (interval −0.170 to −0.011), though 0.557 better than V5. This is a reminder that the blend is a team-score selection, not a total-score optimum.

## 2. Leading candidate and what the additive layer supports

**Recommendation (owner D1, approved).** The leading expected-score **research candidate** is the Phase D blend plus the E2 additive team-profile layer, with the Phase D blend retained as the simpler fallback finalist. This is a research status. It is not an adoption and not Phase F eligibility.

The additive layer is a ridge main-effect correction to the blend's expected team points, built from five opponent-adjusted, point-in-time team-profile inputs (offensive neutral pass rate over expected, offensive pass-minus-rush success rate, offensive explosive-play rate, defensive pass-minus-rush vulnerability, defensive explosive-play rate allowed). It is fit on an expanding window of earlier seasons with fixed ridge scales and no tuning.

**What the evidence supports.** The layer adds **incremental predictive information** over the blend on 2022–2025 development data: a registered team-score gain of 0.087 with a lower bound above δ, a gain over its own 20 shuffled-input copies of 0.089, and no season or early-week regression on team score or margin.

**What it does not establish.** The evidence does not establish the causal mechanism, the identity of the football quantities responsible, or what share of the improvement comes from any single input. Possible contributors that this design cannot separate include real style information, regularization or shrinkage of the base forecast, a systematic correction of base-forecast bias, and diversification across estimators. The shuffled-input comparison shows the gain depends on the real team-input alignment. It does not show why. `V_D` is weakly measured (reliability lower bound 0.043).

**Uncertainties that remain.** The result is exploratory and unconfirmed; pooled margin and total gains for the layer are not registered; total is slightly worse than the blend in one season (−0.025, inside the 0.10 tolerance); and no probability model exists on the additive mean.

**More development modeling before confirmation is not authorized (D3) and is not recommended.** The open question is out-of-sample validity, which only Phase F can address. Further development looks on 2022–2025 would add selection risk while the confirmation season stays unused. The interaction direction stays closed for this cycle and is not reopened.

## 3. Amendment 16

### 3.1 Dispositions that stay exactly as recorded

All development dispositions and adoption restrictions are preserved: the Phase D blend, finalist B and the additive stack are **not adoptable on development-period results**. `parent_adoption_status: blocked_by_amendment_16` stands. Nothing below is retroactive, and no threshold is changed.

### 3.2 Why shuffled controls clear V5 while the real layer adds value

The two statements concern different comparisons.

- The V5 gates compare a candidate with V5. The blend already beats V5 by 0.282 on team score, so a blend plus any small uninformative adjustment also beats V5. Look 13's 20 `add_plc` fits clear the V5 gates in 20 of 20 fits (aggregate team +0.281, margin +0.249, total +0.554) for this reason. Phase D's `blend_pa_v5` (+0.216) and Phase E's `B_perm` and `D_perm` behave the same way.
- The incremental comparison is the layer against its own shuffled copies. The real layer beats them by 0.089 [0.059, 0.118]. The shuffled copies are about 0.002 worse than the blend alone, consistent with an uninformative adjustment adding noise.
- The control also keeps most of the gain in Phase D: `blend_pa_v5` retains 76.4% of the blend's team-score gain (erratum P6). That shows the gain over V5 does not depend on the possession measurements alone. It does not isolate the cause, and no pure R0/V5 blend was ever run.

### 3.3 Four kinds of evidence, kept separate

| Kind | Question | Status today |
|---|---|---|
| Incremental predictive contribution | Does a component improve predictions beyond the reference it is added to? | Supported for the additive layer (look 13) and the possession half of the blend (Phase D, +0.067 over its placebo), on exploratory development data |
| Evidence supporting the proposed football mechanism | Does the improvement come through the football quantities the layer claims to use? | Partial and indirect. Shuffled inputs add nothing, so alignment matters. Mechanism, causation and per-input attribution are not established |
| Independent confirmation eligibility | May a candidate be scored once on the 2026 holdout? | Not authorized for any candidate. A separate Phase F governance decision (2026-12-19 clarification, P7). Amendment 16 binds adoption "on that result" and is silent on confirmation |
| Production adoption eligibility | May a candidate serve the public record? | No. Needs confirmation evidence and a separate promotion contract that resolves Amendment 16 |

### 3.4 Draft prospective amendment (for separate review; not binding)

**Status: draft only.** The owner has not approved this as protocol (D2 is approval to draft and review). It touches neither the protocol nor its YAML. It would be adopted, if at all, by a dated amendment registered before any 2026 access.

**Disclosure.** The governance interpretation below was developed **after** observing the development results, including look 13. It has not been tested against any 2026 result. It cannot be shown here to be stricter or looser than the current rule, and this draft makes no claim that it tightens anything.

**The problem the draft addresses.** Amendment 16 says a family whose negative control clears the gate "is not adoptable on that result". Read literally and applied to a parent that already beats V5, every nested forecast that shares the parent's mean will clear the V5 gates, so adoption of any such family is blocked indefinitely whatever its evidence. Three questions were recorded as open before look 13: which control is the family's negative control, what "clears" means, and whether an adoption restriction bars confirmation. The draft separates the claims the gates can test.

**Draft proposal.**

1. **Preserve the existing record.** The original controls (`blend_pa_v5`, `add_plc`, `int_plc`, `B_perm`, `D_perm`) keep their registered results, and are scored again on the 2026 holdout and reported alongside as mechanism evidence. Original development dispositions stand.
2. **Confirmation eligibility is not barred** by the development-period Amendment 16 outcome. Eligibility rests on the Phase F contract. This would be recorded as an owner decision, because it is the interpretive step that was made after seeing the results.
3. **Claim-matched negative control for the Phase F adoption claim** (the stack against V5). Define it before any 2026 access.

**Proposed construction (the deranged-increment control).**

For a candidate with forecast `S_i = V5_i + Δ_i` for team row `i`, where `Δ_i` is the candidate's full departure from V5, the control for row `i` is `C_i = V5_i + Δ_π(i)`.
- `π` is a derangement within strata of season, week and role (home or away) that matches on the V5 team-score decile, so that the donor increment has the same typical scale and direction of adjustment.
- No row keeps its own increment. Strata with fewer than two rows are merged with the neighboring week and the merge share is reported, as in the E2 feasibility derangements.
- The 20 independent derangements, the aggregation by mean of per-variant losses and the seed are fixed before any 2026 access.
- It is constructed from forecasts and strata only, never from outcomes.

**Statistical rationale.** The claim "the stack carries game-specific information beyond V5" is separated from "any adjustment of V5 improves it". The control keeps the marginal distribution of the increment, including its average shift, its spread and any systematic bias correction, and destroys only its alignment with the game. If the control also clears the V5 gates, the gate cannot separate game-specific information from a generic adjustment for this claim. If it does not clear, the gates are discriminating for the claim.

**Failure conditions (all fixed before 2026 access).**
- The control **clears** if, in the aggregate of its 20 derangements, the V5 gates hold on team score, margin and total: block 95% lower bound above 0, no season worse than V5 by more than 0.10, weeks ≤ 4 gain not below 0. This reuses the registered "clears" definition of look 13.
- If the control clears: adoption of that candidate is blocked on the 2026 result, as Amendment 16 states.
- Independently of the control clearing, the candidate must beat the control's aggregate on team score with a lower bound above 0 for the incremental claim.
- Two further outcomes are recorded and decide nothing alone: the stack against `add_plc`-type shuffled-input controls and against the blend (the incremental claim of the layer).

**Does it preserve the original intent?** Amendment 16 states its intent as a calibration check on the gates: a control that passes shows the gates do not discriminate. The draft keeps that purpose and the same "clears" definition, and applies it to a control that matches the claim being made. Points for and against:
- *For:* it restores the check's ability to discriminate; the literal reading can never be satisfied by a better parent; and no threshold changes.
- *Against:* the control family is chosen after seeing results; the deranged-increment control has not been shown to be discriminating (it was never run, and running it on 2022–2025 would be a new look that is not authorized); a derangement preserving the increment's average shift could clear the gates through a bias correction alone, which would make the control tougher than the original, while a poorly stratified derangement could be too weak; and the choice of "claim-matched" control is itself a researcher degree of freedom.
- *Mitigation available without outcomes:* outcome-blind synthetic checks of discrimination on rehearsal data, and a stratification and seed rule fixed in writing.

**Open choice for the owner (D2 follow-up).** Either keep the literal reading binding, which permanently blocks adoption of any parent sharing the blend's mean, or adopt a claim-matched control as above. This draft does not characterize the second as tighter or looser; whether it is stricter depends on how often each control would clear in practice, which is not yet known.

## 4. Probability readiness (owner D4, approved)

- Finalist B on the frozen blend stays the sole probability finalist and the frozen benchmark this cycle. Its calibration parameters are not transferred to the additive model.
- The additive mean has no probability model. A changed mean needs its own earlier-season forecasts and calibration (program section "Amendment 2", boundaries). The additive layer has out-of-fold forecasts only for 2022–2025, so building earlier folds would need new development work and a look. No such work is authorized.
- Consequence: the additive candidate would enter Phase F for margin and total point forecasts only. The Phase F probability family is {B on the blend}. Win-probability display for the site stays deferred. A probability model on a confirmed additive mean is next-cycle work.
- No protocol amendment is required for this decision.

## 5. Power ratings (owner D5, approved)

Phase C found neither R0 nor F3-A validated. Both overstate home margin on average (bias +1.141 and +1.288, intercept −1.509 and −1.381, against limits of 1). R0 also failed slope (1.445). F3-A passed slope (1.095), coverage (91.7%), V5 non-inferiority, offense and defense contributions and its control. The error is small early (−0.24) and large later (+1.86), and varies by season (+2.10 in 2022, +0.41 in 2024). The scorecard cannot isolate a cause, and no adjustment was authorized. F1 produced no survivor.

A unified rating-and-forecast system is not supported by current evidence: the best forecast is an unrestricted ensemble plus a correction, so "margin equals rating difference" cannot hold without giving up measured accuracy, and unified constructions A and B are already excluded.

**Decision.**
- Retain Operational V5's offense, defense and overall ratings temporarily, described with their actual meaning (efficiency based, not V6 point-scale).
- A separately validated, point-scale rating system with interpretable offense, defense and overall components is preserved as a **next-cycle product objective**. F3-A's narrow Phase C failure makes it a tractable starting point, but that is a judgment, not a result.
- No rating experiment is authorized now, and none is needed for Phase F.

## 6. Path to Phase F

### 6.1 Mandatory prerequisites, in order

1. **Governance freeze (C1).** Record the finalist set and frozen definitions, the comparator, the registered targets and Holm families, the draft Amendment 16 question as an explicit owner decision, and fix stale statuses in the roadmap and program header.
2. **Direct descriptive readout of the frozen look 13 predictions (C2)**, if the owner approves it ([section 7](#7-direct-descriptive-scorecard-of-the-frozen-look-13-predictions)). It is not a prerequisite for Phase F eligibility under this plan, but it supplies the registered absolute-level evidence that Phase F's disclosure and power assessment need.
3. **2026 holdout inventory (C3).** Approve and carry out the Task 4 amendment, extended for V6, in its own reviewed contract. It requires:
   - Manifest lineage through `w16_v1`, with the `w16_epa_*` revisions excluded.
   - Explicit provenance for Weeks 0–6, which have only later manifests as pins.
   - Per-input timing evidence that every football input existed at its week's cutoff. **Missing football-input timing evidence blocks confirmation.** This requirement is unchanged. Missing market coverage does not block.
   - An exposure audit confirming that no finalist shares a fitted component with the exposed candidates, and a disclosure of the comparator's public record.
   - Two runs with identical hashes, stored at `~/cfb_ratings_lab_v6/output/holdout-2026/`. The inventory reads 2026 inputs and computes no forecast, residual or metric.
4. **Phase F forecast generation and rehearsal (C4).** Outcome-blind generation of frozen 2026 weekly forecasts, a scoring receipt that refuses repeat evaluation, deterministic repeat runs and a synthetic-outcome rehearsal. Machinery may be built after C1; forecasts are generated only after C3.
5. **Phase F declaration and one-time scoring (C5).** Separate owner authorization text. Results are preserved before any refit. P3's 2027 forward test is kept.
6. **Promotion (Phase G).** Out of scope: a separate contract that resolves Amendment 16 and covers integration, verification, publication and rollback.

### 6.2 Weeks 7–15 only: a separate prospective amendment, not a fallback

D7 is deferred and there is **no automatic reduced-population fallback**. If the C3 inventory finds that Weeks 0–6 lack timing proof, the plan's default is that confirmation stays blocked. Evaluating only Weeks 7–15 would require its own dated, prospective protocol amendment with explicit owner approval, registered before any 2026 outcome is accessed, and it would have to contain:
- a formal power assessment under amendment 12 for the reduced population (the fraction of games lost, and the minimum detectable effect on each target), written outcome-blind;
- the limits on the claims available: no early-season (Weeks 0–4) validation claim on 2026, because the early-week gates would be not evaluable; no claim that the early-week stability evidence from development carries to 2026;
- the implication for early-season validation: the early-week gate would be carried to the 2027 forward test, and the decision on whether the candidate may be described as early-season validated would wait for it;
- the preserved disclosure that Weeks 0–6 were exposed to other candidates in 2026 and that this amendment follows the owner's knowledge of that timing gap.

### 6.3 Optional or deferred to the next research cycle

A probability model on the additive mean; the separately validated point-scale rating system; E3, tempo and matchup uncertainty; revisiting the interaction; a pure R0/V5 diversification reference; F1-B as a margin or early-season specialist; per-input attribution of the additive layer; durable R2 lab storage (preferred but not required: the holdout contract allows a local copy with the manifest hash recorded in the repository).

### 6.4 Dependencies on Gemini's infrastructure work

None required. The release-archive work (N1a and N1b under `src/cks_picks_cfb/season/archive/`) is not a Phase F prerequisite, and research work writes nowhere in that area. A possible later coupling is rollback evidence in a Phase G promotion contract. Revisit then.

## 7. Direct descriptive scorecard of the frozen look 13 predictions

**Request.** A descriptive readout of the existing registered look 13 predictions: team-score, margin and total MAE for V5, the blend, the additive model and the interaction model; season-level and early-season detail; and comparisons with V5 and the blend. No refitting, optimization, candidate change or reopening of the interaction decision. **Not performed in this session.**

**What exists.** The registered stage `e2-look13-scoring-ecf6be53c35c` holds `predictions.parquet` (arms `blend`, `add`, `int`, the 40 placebo columns and V5 team points) and `outcomes.parquet`, with SHA-256 pins that `report` verifies. Absolute MAE for every arm and slice is deterministic arithmetic on those two files.

**Does it need a separate registered look?** The protocol defines the ledger as a log of scoring runs, with look counts stated on reported results, and records no definition of a look beyond that. By that definition, recomputing summary statistics from already-registered, hash-pinned predictions and outcomes is not a new scoring run: no candidate is fitted or changed, no new data or hypothesis is evaluated, and no decision rule is applied. There is no direct precedent: Phase D's "other reported readings" and look 13's stability detail were computed inside their registered looks, and no post-look recomputation has been done before. Two considerations argue for care: the readout reads outcomes after the decision, and it could be used to inform choices, which is the selection risk that the ledger exists to limit. This is a governance judgment for the owner, so the recommendation below is explicit about the guardrails rather than treating it as obviously costless.

**Recommended path (provisional, owner decision).**
- Treat it as a **descriptive readout contract, C2, with no ledger look**, approved separately by the owner, and recorded as a disclosed reading that decides nothing.
- Pre-declare the table in the contract before any file is opened: the arms; the three targets; pooled, by-season and Weeks 0–4 slices; gains over V5 and over the blend; the existing 2,000-replicate season-week block index and seed for intervals. Intervals are descriptive and never feed a rule.
- Pin inputs by SHA-256 against the registered stage and the verified `report` output; refuse if any hash differs.
- Run it at a checkout of `ecf6be53` or by reading the stage files directly, with a receipt, so it does not disturb the `report` reproduction rule that `run_id` follows HEAD.
- Forbidden in the contract: any refit, new arm or control, threshold, conditional analysis of the interaction, change to the registered decision, or use of the readout to select among candidates. It may not change D1, D3 or any disposition.
- Mark every readout value as exploratory, development period, and as looked at after the registered decision.
- If the owner decides the readout is a look, or wants it counted for disclosure, register it under the existing ledger rather than skipping the entry. This costs one look and no candidate changes.

This path does not alter what is eligible for Phase F, and its absence does not block any step above.

## Owner decisions and status of every recommendation

| Item | Status |
|---|---|
| **D1.** Phase D blend plus E2 additive layer is the leading expected-score research candidate; the blend stays as the simpler fallback finalist | **Approved** |
| **D2.** Draft the prospective Amendment 16 amendment and replacement control for review | **Approved for drafting and review only.** Not approved as binding protocol |
| **D3.** Finalist set: point forecasts {stack, blend}, probability {B on blend}; no further development experiments | **Approved in principle**, subject to confirmation eligibility and the governance contract (C1). No model-development experiment is authorized |
| **D4.** Retain B on the frozen blend as the sole probability finalist; no parameter transfer | **Approved** |
| **D5.** Retain V5 ratings temporarily; point-scale rating system as a next-cycle objective; no rating experiments | **Approved** |
| **D6.** Authorize the extended 2026 inventory | **Deferred** until C3 is reviewed and approved. No 2026 data access |
| **D7.** Weeks 0–6 population rule | **Deferred** until inventory findings. No automatic reduced-population fallback |
| Direct descriptive scorecard path (section 7) | **Provisional recommendation.** Unresolved owner decision |
| Claim-matched negative control (section 3.4) | **Provisional draft.** Unresolved owner decision |
| Weeks 7–15 only evaluation (section 6.2) | **Unresolved**; would be a separate prospective amendment |

## Ordered contracts

All are proposals. Each needs its own owner approval before execution. None authorizes 2026 access, scoring, a ledger look, or a push unless it says so.

1. **C1. V6 pre-Phase F governance and finalist freeze.** Documentation only. Records D1–D5 as decided, drafts the Amendment 16 amendment for owner decision, freezes definitions and the comparator, states the registered Phase F targets and Holm families, and corrects stale roadmap and program statuses. Does not edit the binding protocol or its YAML unless the owner approves an amendment inside C1.
2. **C2. Descriptive readout of the frozen look 13 predictions.** Optional and subject to the owner's governance decision in section 7. Read-only, pre-declared table, hash-pinned inputs, no ledger look unless the owner decides otherwise.
3. **C3. 2026 holdout inventory (extended Task 4).** Isolated implementation in `scripts/research/export_2026_holdout.py` and its tests. Reads 2026 inputs, computes no forecast or metric, and ends in one of two recorded states, "inventory complete, reproducible" or "confirmation-eligible". Requires D6.
4. **C4. Phase F forecast generation, receipt and rehearsal.** Outcome-blind. Requires C1 and C3 and any amendment on population (D7).
5. **C5. Phase F declaration and one-time scoring.** Requires its own authorization text.

## Validation

- `git diff --check`.
- `uv run mkdocs build --strict`.
- The ledger listing under `~/cfb_ratings_lab_v6/output/ratings-lab/v1/ledger/offseason_2027_v1` still holds 13 entries.
- The change touches only documentation paths and no protocol, YAML, code or `conf/` file.

## Handoff/amendments

- **Approval and resume gate:** the owner reviews this persisted review and decides the unresolved items above. The next session is C1 governance planning.
- **Commit policy:** documentation-only plan commit, merged into local `dev`. No push.
- **Amendments:** none recorded.
