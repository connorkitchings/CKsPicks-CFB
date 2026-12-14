# V6 F3: possession team-score preflight

- **Status:** In Progress
- **Created:** 2026-12-13
- **Planner:** Sol
- **Approval source:** owner, 2026-12-13: approved this contract (`docs/plans/2026-12-13/possession-team-score-preflight.md`), including its support rule (usable rows at least 70% of FBS team-units pooled and at least 50% in the band), for a fresh Terra session. Deliverables: the coverage table and the game-level overtime discrepancy receipt. A decision on a possession forecast follows those results. Separate from the [Increment 4 ridge contract](success-rate-ridge-comparison.md), which this work does not gate.
- **Implementation log:** `session_logs/2026-12-14/04-possession-preflight.md`. Planning: `session_logs/2026-12-13/09-v6-increment4-planning.md`.
- **Commit policy:** Separate planning commit. Terra commits code, receipts and Results on local `dev`.

## Goal and acceptance

**Track question (F3):** can scoring efficiency and opportunity creation explain which games will be high-scoring?

This contract is a **preflight only**. It makes no forecast, registers no scoring look, writes no ledger entry and reads no 2026 row. It settles whether the data can support a possession-based team-score contract (T3), and what the overtime labels can be trusted for. [Roadmap](../../planning/v6-roadmap.md) · [Track designs](../../research/v6-alternative-tracks-2026-11.md) · [Research program](../../planning/v6-research-program.md)

**Done when** Results hold:

1. a coverage table showing which comparisons each prior-game band supports, and
2. a game-level overtime discrepancy receipt.

The owner then decides on the overtime facts stage and on drafting the T3 contract.

## Baseline and constraints

Inspected: local `dev` at `a21ad321`.

- [Increment 3](../2026-12-02/repeatable-signals-brief.md#results) deferred opportunity creation for both units, deferred finishing for the offense and closed finishing for the defense. Starting field position was context only. Its matched rows stop at 2021 and at checkpoints 2/4/6/8.
- The overtime facts stage (`ratings-lab/v1/v6-foundation/overtime-facts/9fc64991575e8024`, built by `scripts/research/build_overtime_facts.py`) holds 24 quarantined games: 17 `plays_missing_overtime` (2018 1, 2021 4, 2022 6, 2023 5, 2025 1), 3 `line_score_period_count_invalid`, 2 `overtime_without_tied_regulation`, 1 `plays_exceed_line_scores` and 1 `line_score_sum_mismatch`.
- **Seasons:** 2015–2019 and 2021–2025. 2020 is excluded.
- **Populations:** FBS-vs-FBS headline; FBS-vs-FCS reported separately.
- **Access:** read-only Preview lake and pinned local research mirror. Create-once lab outputs. No provider call, production or serving change.
- **Deferred:** clock tempo, until after the efficiency comparison, and any T3 arm declaration.

## Ordered changes

**Terra write set:** `scripts/research/possession_preflight.py`, `tests/ratings_lab/test_possession_preflight.py`, this contract's Results, the roadmap, the plan index and the session log. No edit to `scripts/research/repeatable_signals.py`, `build_overtime_facts.py` or `src/`.

### Task A: coverage audit (can start on approval)

- Season-to-date opportunity creation, finishing and starting field position at **every week cutoff**, for 2015–2019 and 2021–2025. The cutoff and availability rules are Increment 3's (earliest kickoff of the week; kickoff + 6 h).
- Reuse `repeatable_signals.season_team_games` for the per-game values and missing causes. The runner supplies its own game loaders, because Increment 3's stop at 2021.
- **Inputs only.** Final scores are used for score reconciliation and for nothing else.
- Silver `byplay` for 2015–2019 and 2021 comes from the Increment 3 mirror. For 2022–2025, use the Increment 4 mirror if it exists; otherwise create it with the same read-only, SHA-checked, create-once step. This task does not wait for Increment 4. (At approval that mirror exists: stage `success-rate-ridge-silver-mirror-13dabb0193ec9da0`, [preflight receipt 1](success-rate-ridge-comparison.md#results), built by `scripts/research/success_rate_ridge.py`.)
- Break down by season, unit, prior-game band (0–1, 2–3, 4–5, 6–7, 8+) and population.
- Report coverage under both finishing missing-value rules: the game-drop rule (Increment 3 owner decision 1) and the November cumulative rule.

**Output:** a table marking which comparisons each band supports. **Approved support rule**, carried from Increment 3: usable rows are at least 70% of FBS team-units pooled and at least 50% in the band. Finishing for the defense is reported for coverage only, because Increment 3 closed it.

### Task B: overtime discrepancy receipt (evidence only)

Covers all 24 quarantined games. It certifies nothing and changes no label.

Record three independent facts per game, each as yes, no or undetermined, with its evidence source:

| Fact | Evidence |
| --- | --- |
| 1. **Overtime occurred** | Line scores and certified finals |
| 2. **Regulation scores recoverable** | Line scores reconcile to the finals, with a tied regulation score when the game went to overtime |
| 3. **Overtime plays available** | Silver `plays` and `byplay`, and the raw Bronze `plays` captures |

**Consumer map, by calculation rather than by track.** This follows the [F5 contract](../2026-11-29/f5-predictive-distributions.md), which already separates regulation-margin fitting from its F3 reference distribution over final scores.

| Calculation | Needs |
| --- | --- |
| Final-score labels | Certified final points only. A missing overtime play sequence never discards a valid final-score observation. |
| Regulation-score or regulation-margin targets | Fact 2 |
| Overtime-conditioned fits (for example overtime incidence or the overtime score increment) | Fact 1, plus fact 2 where they use the regulation tie |
| Play-level overtime features | Fact 3 |

**No change to the shared overtime facts stage in this contract.** A new stage identity is proposed only after the owner reviews the receipt, under a dated amendment that states its meaning for both F3 and F5.

## Validation

- Fixtures: empty history, an input game that becomes available after the cutoff, a later play that leaves earlier inputs unchanged, both finishing rules, the season guard (2020 and 2026 refused), and each of the three overtime facts including an undetermined case.
- Rebuilt per-game values for 2015–2019 and 2021 match Increment 3's mirrored inputs and missing causes.
- The receipt lists exactly the stage's 24 game IDs.
- Two runs produce identical output hashes.
- Focused tests, `make check`, `git diff --check` and `uv run mkdocs build --strict`.
- **Stop gates:** a hash mismatch; any need for a provider call; any need to edit Increment 3's runner or the overtime facts code.

## Handoff/amendments

- **Approval gate:** met on 2026-12-13 (see the approval source above). A fresh Terra session implements it with the repository's implement-plan skill.
- **Exit:** the coverage table, the discrepancy receipt, then an owner decision on the overtime stage and on drafting the T3 contract.
- **Amendments:** none.

## Results

Not run.
