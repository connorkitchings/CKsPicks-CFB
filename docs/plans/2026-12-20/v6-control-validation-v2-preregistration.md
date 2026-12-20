# Claim-control validation v2: pre-registration

- **Status:** Locked by the commit that introduces this file. The single run is made from a clean tree at a commit that contains this file. No run, dry run or trial on the real 2025 structure with the scenario grid exists before this commit.
- **Authority:** Owner decision 4 of 2026-12-20 in the [path-to-confirmation contract](v6-path-to-confirmation.md#control-validation-v2-after-a22): one final pre-registered attempt, each revised criterion justified on statistical grounds independent of the result, no tuning or retry. Builds on [Task 3](v6-completion-contract.md#task-3-synthetic-control-validation-outcome-blind) (whose FAIL record stays intact) and on protocol amendments 19 to 22.
- **Code:** `src/cks_picks_cfb/ratings_lab/claim_control.py`, `scripts/research/claim_control_validation.py`, `tests/research/test_claim_control.py`. The receipt records the SHA-256 of both source files and of this document.
- **Data touched before this commit:** unit tests on tiny synthetic fixtures; the 2025 registered forecasts (V5, blend, stack team points, no outcome file) read for descriptive increment statistics and the analytic power table below. No scenario was simulated.

## 1. What is unchanged from Task 3

Claim tested, construction (game-level deranged increments within season-week-group strata and 3x3 cells, merge rules, `e2_placebo` derangement), seed scheme (`stratum_seed`, base 20260928), candidates (blend and stack, **every criterion must hold for both**), 500 replicates per candidate and scenario, synthetic outcomes (truth plus Gaussian noise with the registered 2025 margin variance 287.42 and total variance 275.25), week-block bootstrap (2,000 resamples, seed `DEFAULT_SEED`, lower bound = 2.5th percentile), one-sided 95% Wilson bounds (z = 1.6448536), the minimum of 100 replicates per rate denominator, V1, V3, the merged-cell-share limit (at most 5%), the verdict rules, the refuse-overwrite receipt and the ledger check (13 looks before and after). Replicate noise streams use the same scheme with the tag `claim_control_validation_v2`.

## 2. Revisions and their statistical grounds

### 2.1 Population: weeks 7 to 15 of 2025 (amendment 22)

The simulation structure is the 2025 pregame games of weeks 7 to 15: 465 games (per week 56, 59, 53, 52, 51, 58, 60, 67, 9; week 16 holds one game and is outside the amendment 22 weeks). The amendment 22 gates apply: the "clears" test has **no weeks 0 to 4 condition**. Clears means: on margin and on total, the lower 95% week-block bound of the V5-minus-forecast MAE gain is above 0. Nine week blocks. Strata (weeks merged to at least 60 games by the registered rule): (7, 8), (9, 10), (11, 12), (13), (14, 15). The real 2026 population is 446 games; 465 is the closest available 2025 analogue.
Ground: the validation should resemble the claim it licenses.

### 2.2 Variants: 20 to 100

Control variants rise from 20 to 100 (revises the amendment 21 control definition; applied to the protocol text only on PASS, section 5). Seeds follow `stratum_seed(m, season, first week of group, cell id)` for m = 0..99, so variants 0 to 19 equal the Task 3 variants.
Ground: the decision uses the mean of per-variant losses. Its Monte Carlo SE is SD/sqrt(variants), which falls by sqrt(5) = 2.24 from 20 to 100 variants.

### 2.3 V4: Monte Carlo SE of the mean control loss (limit 0.02 unchanged)

Per replicate, scenario, target and candidate: `SE = SD(per-variant mean absolute error, ddof = 1) / sqrt(100)`. Aggregation as in the old V4: averaged over the 500 replicates, then the **worst case over scenario, target and candidate** must be at most 0.02 points. The merged-cell-share limit is unchanged.
Ground: the old criterion bounded the max-min range of the per-variant MAEs. The expected range of n draws is about 3.7 SD at n = 20 and grows without bound with n, so no variant count can meet any fixed limit; it measures the number of variants, not the quality of the control. The mean control loss is the quantity the decision uses (the control "clears" and "candidate beats control" tests read it), and its error from finitely many variants is exactly SD/sqrt(variants). The limit 0.02 points is retained; it is small against the roughly 0.1 to 0.3 point MAE gains the decision resolves.
Disclosure: the published Task 3 worst range was 0.441 at 762 games and 20 variants, an implied SD of about 0.118. Scaling by sqrt(762/465) for the smaller population and dividing by sqrt(100) gives an expected worst SE of about 0.015, below 0.02. The limit was fixed by the owner and is not adjusted to this expectation.

### 2.4 S2 and S3 sizing: fixed formula

Notation: for a candidate K, the real 2025 increment is delta = K - V5 per role (home, away), restricted to the 465 games. In target space, delta_margin = delta_home - delta_away and delta_total = delta_home + delta_away. `RMS_t` is the root mean square of delta_t over games.

- **Formula.** Displacement D_t = 3 x RMS_t for each target t. S2 (bias correction): truth and candidate both shift every game by D_t on target t, in the direction (sign) of the real mean shift of the candidate on that target. S3 (generic shrinkage): truth and candidate both equal the real generic slope term g (the regression of delta on V5, centred, per role) multiplied by a factor lambda_t = D_t / RMS(g_t) on each target, so the RMS displacement equals D_t. Shape and direction stay the real ones. Role values follow from margin and total as (total + margin)/2 and (total - margin)/2.
- **Resulting sizes (points).** Blend: D_margin 7.45, D_total 10.18 (slope factors 11.8 and 20.6). Stack: D_margin 8.60, D_total 14.33 (slope factors 25.4 and 31.4). The real generic components are far smaller (blend role-mean shift: margin +0.37, total -1.05; slope RMS 0.63 and 0.49), which is why Task 3 gave 1 to 12 clears in 500.
- **Ground (analytic power, no draws).** With outcome noise SD sigma (margin 16.95, total 16.59) and a truth displacement d, the V5 absolute error is |e + d| against the candidate's |e|; the per-game MAE gain has the exact folded-normal mean d(1 - 2 Phi(-d/sigma)) + 2 sigma(phi(d/sigma) - phi(0)), approximately d^2/(2.507 sigma), and standard deviation about d. The lower 95% bound clears when mean/SE exceeds 1.96 with SE = sqrt(sum of per-game variances)/n. With n = 465 the per-target power is 0.980 (blend margin S2), 0.987 (blend margin S3), at least 0.997 for the stack margin, and at least 0.9999 for total. Targets are independent, so the joint power is the product: blend 0.980 (S2) and 0.987 (S3); stack 0.997 and 0.998. Expected support is 490, 493, 498 and 499 of 500 against the minimum of 100. The multiple 3 is the smallest integer at which the weakest per-target power is at least 0.95 (a multiple of 2 gives about 0.77 for the blend's margin, 2.5 about 0.92). The model ignores week-block clustering and the nine-block bootstrap, which can only lower these figures modestly; a fall of the joint power below 0.2 (support below 100) is not plausible.
- The numbers are recomputed from the registered forecasts and recorded in the receipt (`size_formula`, `analytic_power`). They are not inputs to the verdict and are not adjusted after the run.

### 2.5 S6 (reported, not a criterion)

Truth equals the candidate's own forecast, including its level shift (the candidate keeps its role mean). Reported per candidate: candidate clears, control clears, candidate beats control. **Not a pass/fail criterion**: its purpose is to show whether a correct candidate can clear at this population size (S4's truth removes the role mean while the candidate keeps it, so S4 understates power). Registering it as a criterion would add a power requirement the owner did not set.

### 2.6 Other scenarios

S0, S1, S4 (weak 0.5, strong 1.0) and S5 are unchanged in definition (using the real increment on the 465 games); S4 weak and S5 are reported without criterion.

## 3. Criteria and verdict (for blend and stack, all must hold)

| Criterion | Denominator and rule |
|---|---|
| V1 | S0 and S1: candidate "confirmed" (clears) in at most 5% of 500; Wilson upper bound at most 0.05 |
| V2 | S2 and S3: among replicates where the candidate clears, the control also clears in at least 80%; Wilson lower bound at least 0.80; denominator under 100 means unsupported |
| V3a | S4 strong: control clears in at most 10% of 500; Wilson upper bound at most 0.10 |
| V3b | S4 strong: the candidate's gain over the control has a positive lower block bound on both targets in at least 80% of 500; Wilson lower bound at least 0.80 |
| V4a | Worst mean Monte Carlo SE of the mean control loss at most 0.02 |
| V4b | Merged-cell share at most 5% |

**PASS:** every criterion holds with its Wilson bound on the passing side, for both candidates. **FAIL:** any point estimate violates its limit. **INCONCLUSIVE:** otherwise (including an unsupported denominator). Only PASS can activate amendment 21 (revised).

Foreseeable outcome, disclosed before the run: the blend's V3b was 402/500 (0.804, lower bound 0.773) at 762 games in Task 3, so at 465 games the criterion is likely to land at or below its limit for the blend. V3 is unchanged by owner decision and is not adjusted.

## 4. Run discipline

One run: `uv run python -m scripts.research.claim_control_validation run --lab-root ~/cfb_ratings_lab_v6/output`, from a clean tree at a commit containing this document and the code. The receipt is `ratings-lab/v1/runs/claim-control-validation-v2-<commit12>/receipt.json` and the run refuses to overwrite it. A completed run is final whatever the verdict: no retune, rerun, larger sample or change of any number above. A crash before any receipt is written may be rerun only after a purely mechanical fix, recorded in the results section; nothing in a partial output may inform any specification.

## 5. Consequence of each verdict

- **PASS:** the amendment 21 text in the protocol and `protocol.yaml` is revised to 100 variants and the Monte Carlo SE definition of V4 and marked operative, citing the receipt. The "clears" definition for 2026 is already that of amendment 22.
- **FAIL or INCONCLUSIVE:** amendment 21 stays inoperative, literal amendment 16 governs Phase F, and the decision returns to the owner before any declaration. This run does not decide the owner question.
