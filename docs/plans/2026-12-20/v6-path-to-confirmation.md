# V6 path to confirmation: Phase F readiness

- **Status:** Approved 2026-12-20 for R1 (Week 7 and Week 14 evidence recovery), amendment 22, claim-control validation v2 and Task 5a (machinery and synthetic rehearsal). Task 5b, the Phase F declaration, one-time scoring and promotion are **not** authorized.
- **Created:** 2026-12-20
- **Planner:** Sol
- **Approval source:** Owner, 2026-12-20: approved the plan and decisions 1–6 under [Owner decisions](#owner-decisions-2026-12-20).
- **Implementation log:** Planning: `session_logs/2026-12-20/11-v6-path-to-confirmation-planning.md`. Each task records its own log under `session_logs/`.
- **Commit policy:** Each task commits locally on its own branch and merges into local `dev`. No push.
- **Context:** Builds on the [V6 completion contract](v6-completion-contract.md) (Tasks 2–4 done), the [holdout readiness plan](../2026-11-12/05-holdout-replay-readiness.md), the [research protocol](../2026-11-12/02-offseason-research-protocol.md) and the [pre-Phase F review](v6-pre-phase-f-review.md). None is repeated here.

## Goal and acceptance

Make Phase F runnable: fix the 2026 population, register the claim limits, settle the negative-control question once, and build the forecast machinery, all before any 2026 outcome is accessed.

Done when: each 2026 week is recorded as verified or excluded with dated evidence; amendment 22 is in the protocol and `protocol.yaml`; the control v2 run has a receipt reading PASS, FAIL or INCONCLUSIVE; the frozen fits are hashed and the machinery rehearsed on synthetic outcomes; the ledger holds 13 looks; and no real 2026 forecast, residual or scoring label exists.

## Baseline and constraints

- Local `dev` at `af36672f`, many unpushed commits. The untracked file `0` in the repository root and the Gemini `n1a-local-release-archive` worktree are untouched.
- Ledger: 13 looks in `~/cfb_ratings_lab_v6/output/ratings-lab/v1/ledger/offseason_2027_v1`. V5 stays live; this program does not change production.
- Weeks 0–6 have no pre-cutoff manifest (every pin comes from `w7_v1`, stamped 2026-10-11 or later) and are **not** recovered. Weeks 8–13 and 15 verify. Week 7 and Week 14 are the R1 targets.
- Amendment 16 governs promotion until a claim-matched control is operative. Today `protocol.yaml` requires a negative control (`families.negative_control_required: true`) but the `phase_f` block declares none, so Phase F has no route to adoption until control v2 or an owner-named control settles it.

## Findings behind the plan

1. **Scorecard.** The stack beats V5 in every development season (team −3.85%, margin −2.32%, total −4.71%). Over the blend: team 0.087 [0.058, 0.116], margin 0.061 [0.005, 0.116], total 0.077 [0.014, 0.137]. The stack's margin advantage over the blend sits almost entirely in weeks ≤ 4 (0.196 early, 0.010 later). Total and team gains hold in later weeks.
2. **Power (disclosure for amendment 22).** Normal approximation from development-block standard errors scaled to n, assuming effects carry over unchanged. This is optimistic after 13 looks because selected effects shrink on new data.

| Population (games) | Margin vs V5: stack / blend | Total vs V5 | Stack beats blend on team score |
|---|---|---|---|
| Full 2026, Weeks 0–15 (775) | ~0.50–0.60 / ~0.45–0.55 | ≥ 0.95 | ~0.85 |
| 2026 Weeks 7–15 (446) | ~0.25–0.35 / ~0.30–0.40 | ~0.85–0.95 | ~0.50 |
| 2026 Weeks 7–15 + full 2027 (~1,220) | ~0.65–0.75 | ≈ 1 | ~0.95 |

   Total is well powered; margin is underpowered in any single season. The most likely 2026 outcome on Weeks 7–15 is partial confirmation (total only).
3. **Control FAIL is a specification failure, not evidence against the control.**
   - V4 used the max−min range over 20 per-variant MAEs (`claim_control.loss_spread`). Range is about 3.7 SD of the per-variant spread and grows with variant count, so no count could meet 0.02. The decision uses the variant mean, whose Monte Carlo SE is about 0.02–0.026 at 20 variants and about 0.01 at 100.
   - V2 lacked support because S2 (role-mean shift: blend 2025 margin +0.64, total −1.32 against residual SD about 17) and S3 (small shrinkage slope) were sized to the real, small generic increment, so candidates cleared in 1–12 of 500 replicates (minimum 100).
   - S4 understates power: its truth removes the role mean but the candidate keeps it. No scenario tested a correct candidate including its level shift.
   - V1 held (0/500 false confirmations), V3 held (0/500 when the candidate had real game-specific information), and the gain over the control held for the stack (96%) and was marginal for the blend (80.4%, lower bound 0.773).
4. **Week 14** is a classification issue: `score_reconciliation_exceptions.json` is read only by the verification gate (`src/cks_picks_cfb/season/inputs.py:93` → `season/verification.py:1446`), and the Week 14 commit `6412d5cb` (61 seconds after the cutoff) adds entries derived from a manifest captured before the cutoff. **Week 7** is likely recoverable: `observations` and `scoring_events` come from rebuild `rebuild/6b/6b-replay-w6-20261014-r1/`, a derivation of verified `byplay`/`drives` versions, and `venues` (`338f3e65`) is static reference data that verifies from Week 8 on.
5. **Population size.** Weeks 7–15 is 446 FBS-vs-FBS games (58% of 775) if both resolve; 387 if Week 7 fails; 377 if Week 14 also fails.

## Owner decisions (2026-12-20)

1. **D7:** the 2026 Weeks 7–15 holdout, limited to weeks that pass verification. No recovery of Weeks 0–6. Early-season confirmation is left to the 2027 forward test.
2. **R1 authorized.** The verification-only reading of the exceptions file is accepted if code inspection proves it and the proof is documented. No genuine timing requirement on forecast inputs is relaxed. The ruling is made after seeing the gap and is disclosed as such.
3. **Amendment 22 authorized once R1 is done.** Registered before any 2026 outcome is accessed.
4. **Control v2: one final pre-registered attempt.** Each revised criterion is justified on its own statistical grounds, independent of the run's result. The specification is locked before the run, with no tuning or retry. FAIL or INCONCLUSIVE means literal amendment 16 governs and the decision returns to the owner before any declaration.
5. **Task 5a authorized now**, in parallel with R1, A22 and V2.
6. **Still gated:** Task 5b, the declaration, scoring and promotion. No push.

## Ordered changes

Order: R1 and 5a in parallel → A22 (after R1) → V2 (after A22). Workers are Terra sessions; each task stops only for a material conflict.

### R1: Week 7 and Week 14 evidence recovery
- **Scope:** read-only. No finals, no provider calls, no 2026 candidate performance.
- **Work:**
  - Week 7 `observations` and `scoring_events`: reproduce their SHA-256 from the verified `byplay`/`drives` pins with the rebuild's pinned code, or verify the rebuild's receipt lists those input hashes.
  - Week 7 `venues`: show an earlier pre-cutoff version with identical rows for the games in scope.
  - Exceptions file: document by code path (`inputs.py:93`, `verification.py:1446`, plus a repository search for other readers) that it feeds only verification gates.
  - Extend `scripts/research/export_2026_holdout.py` to write a dated evidence file; rerun the inventory twice with identical hashes.
- **Acceptance:** each week ends as verified or excluded, with the evidence cited. Any input without proof keeps its week excluded.
- **Validation:** exporter tests, two identical runs, ledger still 13.
- **R1 result (2026-12-20, branch `connor/v6-r1-evidence-recovery`):** Weeks 7 and 14 are **verified**; Weeks 8–15 are all verified and the population is **446** FBS-vs-FBS games (Weeks 7–15). Weeks 0–6 stay unrecovered by design. Evidence: `docs/plans/2026-12-20/evidence/r1-recovery-2026-12-20.json` (inputs to the check) and `docs/plans/2026-12-20/evidence/holdout-week-evidence-2026-12-20.json` (exporter output, SHA-256 `2d0ec58aa60983096b3f24f91416d94d9c3680dbae855addf202bafab2563c7f`). Two exporter runs wrote identical `evidence`, `export_manifest`, `inventory.json` and `inventory.md` hashes (`~/cfb_ratings_lab_v6/output/holdout-2026-r1/run1` and `run2`); a run without `--recovery` reproduces the earlier inventory hashes unchanged; the ledger still holds 13 files.
  - **Week 7 `observations` and `scoring_events`:** reproduced byte for byte (`fb8e1ae2…`, `02069967…`) by the pinned code of rebuild `6b-replay-w6-20261014-r1` (commit `57113245`) from the verified Week 7 `byplay`, `finals` and `reconciliation` pins plus the Week 6 source lock committed 2026-10-11. All 47 code files are blob-identical at the last commit before the cutoff (`26ab0b08`, 2026-10-13T13:36Z). Byte identity needs pyarrow 20.0.0, the writer that wrote the pinned objects; pyarrow 26 gives equal frames but different bytes. `drives` is not read by that stage and is timed separately (verified). The check reads Weeks 0–6 results only as inputs to that derivation (they are Week 7 forecast inputs) through `scripts/research/reproduce_w7_scoring_inputs.py`; no Week 7 or later result is read.
  - **Week 7 `venues` (`338f3e65`):** an earlier version stamped 2026-08-11T12:54Z (`bee1f3c7…`, 150 rows) holds all 59 Week 7 venues (and all 142 for Weeks 7–15) with identical values in every column both versions carry. The pinned version adds one populated column, `constructionYear` (null in the earlier one), which only the ingester reads; it is excluded from the comparison and a repository scan proves no other reader. This is identical on every attribute any code reads, not byte-identical rows. Venues feed only the display `game_venues` table (name, city, state, country, timezone).
  - **`score_reconciliation_exceptions.json` (Weeks 7 and 14):** the loaded exceptions (`SeasonInputs.score_exceptions`) have exactly one consumer, `season/verification.py:1446`, which returns problem strings; at load, `inputs.py:383` only raises on unreconciled scoring. They never alter events or observations. Eleven repository files read the file or its pin; each is classified (verification gate, pin integrity, pin copy, writer, audit report, research report, timing inventory) and none feeds a forecast. The exporter fails the ruling if an unclassified reader appears, and a test pins the reader list. **Owner ruling recorded:** an input proven to feed only verification gates carries no forecast information, so its commit time is not a timing gate. This is an interpretation made after the gap was seen, disclosed as such; no timing requirement on a forecast input is relaxed. Two readers are not gates (`scripts/analysis/audit_v5_ratings.py`, an after-the-fact audit; `scripts/research/run_score_attribution_investigation.py`, a descriptive report). Reading the owner's stop condition as "any reader that feeds forecast information", Week 14 stays verified; reading it as "any reader that is not a gate", the ruling fails and both Week 14 (10 games) and Week 7 (59 games, same file) stay excluded, leaving 377 games. The first reading is applied and flagged for the owner.
  - **Week 7 manifest stamp (2026-10-14T14:42Z, after the 2026-10-13T18:00Z cutoff):** judged not a forecast input. It records hash pins and cutoffs; every pinned input is proven on its own, as the 2026-11-24 Week 7 resolution requires. The declared Week 7 cutoff was added after the fact (commit `5a7196d4`) but cannot change the football information set: any cutoff from 2026-10-11T08:30Z (last earlier kickoff plus 6 hours) to before the first Week 7 kickoff (2026-10-13T23:00Z) leaves the same games played, and the exporter checks the declared cutoff is inside that window. Accepted only when every other Week 7 input is proven.
  - **Left for amendment 22:** state weeks 7–15 verified and 446 games; disclose the ruling and the venues and manifest interpretations as made after seeing the gap; Week 7 market quotes stay uncovered (0 of 59 lined); Weeks 0–6 exposure and the early-week claim limits as already planned.

### Amendment 22: population, claims and the 2027 role (after R1)
- Protocol amendment plus `protocol.yaml` mirror, before any 2026 outcome is accessed.
- States: the verified weeks; the power table above; no Weeks 0–4 or early-season claim on 2026; the early-week gate moves to the 2027 forward test; the 2027 role (early-week gate plus margin for a partially confirmed candidate, reported separately, no pooling); the Weeks 0–6 exposure disclosure; a "clears" definition without the weeks 0–4 condition.
- **Validation:** protocol and YAML agree; `uv run mkdocs build --strict`.
- **Amendment 22 result (2026-12-20, branch `connor/v6-amendment-22`):** registered in the [protocol](../2026-11-12/02-offseason-research-protocol.md) (entry "Amendment 2026-12-20 (owner approved amendment 22 ...)") and mirrored in `conf/research/offseason_2027/protocol.yaml` (keys `phase_f_population`, `phase_f_claim_limits`, `forward_test_2027_role`, `phase_f_governing_rule`; `phase_f.claim_population` is now `fbs_vs_fbs_regular_season_weeks_7_15` and `phase_f.reduced_population` is `registered_by_amendment_22`). Population: Weeks 7–15, 446 games; Weeks 0–6 excluded and not recovered. No outcome of any 2026 week was accessed. The entry discloses the power table, the claim limits, the 2027 role, the exposure facts the documents support, the three interpretations made after the gap was seen (with the 377-game fallback if the owner reverses the exceptions-file ruling), and the governance gap (amendment 16 governs until control v2). It states the control "clears" test without the weeks 0–4 condition and removes the pooled Weeks 0–4 gate from the 2026 gates only.
  - Judgments for the owner: (1) the exposure paragraph does not assert that V5's Weeks 0–6 record is a Stage 6B reconstruction or that Weeks 0–4 were never forecast in real time, because the documents reviewed do not state either; they record Weeks 0–3 as verified replay and Week 5 as a live forecast, and the entry says so and nothing more. (2) The Week 7 market-coverage handling cites the existing rules (missing coverage does not block; market is L2 monitoring only; identical game coverage) rather than making a new one. (3) Removing the pooled Weeks 0–4 gate from the 2026 gate list is a direct consequence of "no Weeks 0–4 claim on 2026"; `adoption.early_weeks_not_worse_than_v5` for the 2027 forward test is unchanged.

### Control validation v2 (after A22)
- Pre-registration commit, then one run.
- Changes from the failed run, each justified on statistical grounds:
  - V4 becomes the Monte Carlo SE of the mean control loss over variants, limit 0.02 unchanged.
  - Variants rise from 20 to 100 (revises the amendment 21 control definition).
  - S2 and S3 are sized by a fixed formula to the real increment's scale so V2 gets support.
  - S6 is added and reported: the candidate is correct, including its level shift.
  - The simulation uses the 2025 structure of the verified weeks and the amendment 22 gates.
- Unchanged: V1, V3, the Wilson rule, one-run discipline.
- **Pre-registration:** [v6-control-validation-v2-preregistration.md](v6-control-validation-v2-preregistration.md) (locks every number and formula before the run).
- **Control v2 result (2026-12-20, branch `connor/v6-control-v2`):** **FAIL**, run once from pre-registration commit `a62dcf01b071`; amendment 21 stays inoperative, amendment 16 governs, and the decision returns to the owner before any declaration. Failing criteria: V2 S3 for the blend (0.711), V3 candidate-beats-control for the blend (0.554) and V4 for the stack (0.0245, S3 total). Receipt `ratings-lab/v1/runs/claim-control-validation-v2-a62dcf01b071/receipt.json`, SHA-256 `5e515c8b275ce6129f3cf4c4c67821fd7a3753179cf6bbe7cd57ba9e59c5cd0d`. Detail: [Results: control validation v2](v6-completion-contract.md#results-control-validation-v2).
- Amendment 21 (revised) becomes operative only on PASS. FAIL or INCONCLUSIVE leaves amendment 16 in force.

### Task 5a: frozen fits and machinery (parallel)
- Fit the stack, the blend and B through 2025 under their registered procedures and hash them.
- Build the forecast machinery with a receipt that refuses a repeat evaluation.
- Rehearse on synthetic outcomes. No real 2026 forecast, residual or label.

**5a results (2026-12-20, branch `connor/v6-task5a-machinery`, code commit `a1f91bb9`):**
- Frozen fits written once to `~/cfb_ratings_lab_v6/output/ratings-lab/v1/frozen-fits/phase-f-a1f91bb95156/` (manifest SHA-256 `68867e9c379cd601be29e371979864bf79b7b646bb0b19ccd50e796c1e6a216e`): stack `09be6260…`, F3-A `680b6783…`, blend `4184c309…`, B `308e39fd…`. A second full recomputation (`verify`) reproduced every hash.
- Each procedure first reproduced its registered fold with zero gap: the stack through 2024 equals look 13's 2025 `add` predictions, fold size 8,870 and sigma2; B through 2024 equals Phase E's 2025 scale; F3-A's 2022 fold is bit-identical to look 8 and its 2025 forecasts equal Phase D; the blend rule equals Phase D's blend.
- Machinery: `scripts/research/phase_f_machinery.py` (`PhaseFSpec` carries the verified weeks and the early-week gate as inputs; `forecast`, `build_declaration`, `score`, `verify_receipt`). `score` needs the exact text "Authorized: score Phase F.", writes a create-once started marker before the ledger look (look 14) and before the outcome loader, and refuses any repeat. The real environment's outcome loader refuses; none exists.
- Rehearsal on synthetic 2026-labelled data in a temporary lab passed (`scripts/research/phase_f_rehearsal.py`); the canonical ledger still holds 13 looks.
- Gaps for 5b and amendment 22: the pass rule for a hypothesis (Holm-adjusted bootstrap p at most 0.05 with a positive lower bound), the not-worse-by-0.10 tolerance read as a pooled MAE difference, and the label when the stack passes but does not beat the blend while the blend fails (reported as partial confirmation) are the machinery's reading of amendment 19 and need confirming in the declaration. The 2026 pregame inputs (five E2 profiles, F3-A term rows with R0, V5 team points and sigma, games completed) are 5b's to build.

### Placeholders (not authorized)
- **Task 5b:** outcome-blind real 2026 forecasts, hashed, then the declaration commit. Needs amendment 22 registered and the control question settled.

### Results: Task 5b (2026-12-20; declaration not built, nothing scored)

- Controls: only `blend_pa_v5` is eligible (strict point-in-time, 2025 anchor at zero gap). `add_plc` (74 Week 14 row assignments take a Week 15 donor identity) and `B_perm` (182 of 446 games, 40.8%, take a later week's input) are blocked; frozen fits retained as development evidence. Stack and B are "reported, not adoptable". Details: [controls note](v6-task5b-controls.md), amendment 23.
- Population corrected prospectively to 445 games (game 401874049 absent from the Week 14 pre-cutoff schedule); amendment 22's 446 stands as history.
- Forecasts for the stack, blend, B and `blend_pa_v5` are byte-reproducible; hashes and the declaration command are in the [forecasts note](v6-task5b-forecasts.md). R0 for 2026 is verified only against synthetic fixtures; neutral-site handling matches the registered convention.
- Open for the owner: the Holm family for the control, approval to build the declaration, and the "reported, not adoptable" labels.
- **Task 6:** one-time score, only on the exact text "Authorized: score Phase F."
- **Task 7:** promotion contract (full, target-specific or none) and pre-registration of the 2027 forward test.

## Validation

Per task as above. For this contract: `git diff --check`, `uv run mkdocs build --strict`, ledger directory count 13, and `git diff --stat dev` limited to `docs/plans/` and `session_logs/`.

## Handoff/amendments

Resume gate: owner approval recorded above covers R1, A22, V2 and 5a only. Next action: Terra runs R1 and 5a in parallel. A mechanical amendment may proceed if architecture, interfaces, scope and acceptance are unchanged; a material conflict returns to Sol. Amendments are recorded here with reason, previous approach, revised approach and impact. None so far.


## Update 2026-12-21

Pre-declaration remediation (decision rules, declaration binding, outcome loader, V5 parity gate, wiring anchors): see [the contract](../2026-12-21/v6-pre-declaration-remediation.md). The V5 parity gate currently fails on Week 14.
