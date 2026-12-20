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

### Amendment 22: population, claims and the 2027 role (after R1)
- Protocol amendment plus `protocol.yaml` mirror, before any 2026 outcome is accessed.
- States: the verified weeks; the power table above; no Weeks 0–4 or early-season claim on 2026; the early-week gate moves to the 2027 forward test; the 2027 role (early-week gate plus margin for a partially confirmed candidate, reported separately, no pooling); the Weeks 0–6 exposure disclosure; a "clears" definition without the weeks 0–4 condition.
- **Validation:** protocol and YAML agree; `uv run mkdocs build --strict`.

### Control validation v2 (after A22)
- Pre-registration commit, then one run.
- Changes from the failed run, each justified on statistical grounds:
  - V4 becomes the Monte Carlo SE of the mean control loss over variants, limit 0.02 unchanged.
  - Variants rise from 20 to 100 (revises the amendment 21 control definition).
  - S2 and S3 are sized by a fixed formula to the real increment's scale so V2 gets support.
  - S6 is added and reported: the candidate is correct, including its level shift.
  - The simulation uses the 2025 structure of the verified weeks and the amendment 22 gates.
- Unchanged: V1, V3, the Wilson rule, one-run discipline.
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
- **Task 6:** one-time score, only on the exact text "Authorized: score Phase F."
- **Task 7:** promotion contract (full, target-specific or none) and pre-registration of the 2027 forward test.

## Validation

Per task as above. For this contract: `git diff --check`, `uv run mkdocs build --strict`, ledger directory count 13, and `git diff --stat dev` limited to `docs/plans/` and `session_logs/`.

## Handoff/amendments

Resume gate: owner approval recorded above covers R1, A22, V2 and 5a only. Next action: Terra runs R1 and 5a in parallel. A mechanical amendment may proceed if architecture, interfaces, scope and acceptance are unchanged; a material conflict returns to Sol. Amendments are recorded here with reason, previous approach, revised approach and impact. None so far.
