# V6 F3: possession team-score preflight

- **Status:** Implemented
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
- **Amendments:** [corrective amendment, 2026-12-14](#corrective-amendment-2026-12-14).

## Results

Run 2026-12-14. No forecast, no scoring look, no ledger entry, no 2026 row and no provider call. External reads were the Preview lake only.

**What these results mean.** They measure *availability*: whether a value exists for a team at a forecast cutoff. They say nothing about whether that value predicts scoring. Passing the coverage thresholds makes a measurement **eligible for experimentation only**.

### Coverage

A row is one scheduled FBS team-game and unit (offense or defense). A value is the season-to-date opponent-adjusted value (Increment 3's adjuster) from inputs available at the week's cutoff.

**What "prior games" counts.** Only earlier-week **FBS-vs-FBS** games of the same season whose kickoff + 6 h is at or before the week's earliest kickoff. Games against FCS opponents never count and never supply values. A team that opened against an FCS opponent therefore has one fewer counted game than it has played: after one FCS game it still has no input, and it sits in the 0–1 band longer. The band is a count of usable evidence, not of games played. The FBS-vs-FCS population is the population of the *forecast* game; its inputs follow the same FBS-vs-FBS rule.

**Approved rule, FBS-vs-FBS:** usable rows at least 70% pooled and at least 50% in the band. Shares are percentages. [Immutable evidence](#evidence): `coverage.json`, keys `<population>.<rule>.<unit>`.

| Rule and unit | Rows | Pooled | 0–1 | 2–3 | 4–5 | 6–7 | 8+ | Result |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Opportunity creation, offense | 14,752 | 90.9 | 48.6 | 100.0 | 100.0 | 100.0 | 100.0 | Eligible from 2–3; 0–1 not supported |
| Opportunity creation, defense | 14,752 | 90.9 | 48.6 | 100.0 | 100.0 | 100.0 | 100.0 | Eligible from 2–3; 0–1 not supported |
| Finishing, game-drop rule, offense | 14,752 | 90.1 | 44.8 | 99.6 | 100.0 | 100.0 | 100.0 | Eligible from 2–3; 0–1 not supported |
| Finishing, game-drop rule, defense | 14,752 | 90.2 | 45.0 | 99.6 | 100.0 | 100.0 | 100.0 | Coverage only (closed) |
| Finishing, November cumulative rule, offense | 14,752 | 68.4 | 44.8 | 85.6 | 78.6 | 72.1 | 63.8 | **Not supported** (pooled below 70%) |
| Finishing, November cumulative rule, defense | 14,752 | 68.5 | 45.0 | 85.5 | 78.9 | 72.3 | 63.8 | Coverage only (closed) |
| Starting field position (context), offense | 14,752 | 90.9 | 48.6 | 100.0 | 100.0 | 100.0 | 100.0 | Eligible from 2–3; 0–1 not supported |
| Starting field position (context), defense | 14,752 | 90.9 | 48.6 | 100.0 | 100.0 | 100.0 | 100.0 | Eligible from 2–3; 0–1 not supported |

**FBS-vs-FCS, reported separately** (no support verdict; the approved rule is applied to the headline population). Same evidence file.

| Rule and unit | Rows | Pooled | 0–1 | 2–3 | 4–5 | 6–7 | 8+ |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Opportunity creation, offense | 1,144 | 60.0 | 39.5 | 100.0 | 100.0 | 100.0 | 100.0 |
| Opportunity creation, defense | 1,144 | 60.0 | 39.5 | 100.0 | 100.0 | 100.0 | 100.0 |
| Finishing, game-drop rule, offense | 1,144 | 57.9 | 37.0 | 98.1 | 100.0 | 100.0 | 100.0 |
| Finishing, game-drop rule, defense | 1,144 | 58.0 | 37.0 | 98.5 | 100.0 | 100.0 | 100.0 |
| Finishing, November cumulative rule, offense | 1,144 | 50.3 | 37.0 | 77.5 | 71.0 | 64.7 | 76.6 |
| Finishing, November cumulative rule, defense | 1,144 | 50.3 | 37.0 | 78.6 | 71.0 | 64.7 | 74.0 |
| Starting field position (context), offense | 1,144 | 60.0 | 39.5 | 100.0 | 100.0 | 100.0 | 100.0 |
| Starting field position (context), defense | 1,144 | 60.0 | 39.5 | 100.0 | 100.0 | 100.0 | 100.0 |

**Pooled share by season.** The season × band cells for every rule, unit and population are in `coverage.json`, keys `<population>.<rule>.<unit>.seasons`.

| Population, rule and unit | 2015 | 2016 | 2017 | 2018 | 2019 | 2021 | 2022 | 2023 | 2024 | 2025 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| FBS-vs-FBS: Opportunity creation, offense | 91.0 | 90.9 | 90.9 | 90.9 | 91.1 | 90.8 | 90.5 | 90.8 | 90.9 | 90.9 |
| FBS-vs-FBS: Opportunity creation, defense | 91.0 | 90.9 | 90.9 | 90.9 | 91.1 | 90.8 | 90.5 | 90.8 | 90.9 | 90.9 |
| FBS-vs-FBS: Finishing, game-drop rule, offense | 90.5 | 90.5 | 90.7 | 90.7 | 90.7 | 89.0 | 89.4 | 89.8 | 90.2 | 89.7 |
| FBS-vs-FBS: Finishing, game-drop rule, defense | 90.6 | 90.7 | 90.7 | 90.8 | 90.7 | 89.3 | 89.1 | 89.7 | 90.3 | 89.8 |
| FBS-vs-FBS: Finishing, November cumulative rule, offense | 81.3 | 82.5 | 83.2 | 81.9 | 84.1 | 51.2 | 47.9 | 61.8 | 63.0 | 48.6 |
| FBS-vs-FBS: Finishing, November cumulative rule, defense | 81.2 | 82.5 | 83.2 | 81.9 | 84.1 | 51.9 | 48.0 | 62.4 | 62.7 | 48.5 |
| FBS-vs-FBS: Starting field position (context), offense | 91.0 | 90.9 | 90.9 | 90.9 | 91.1 | 90.8 | 90.5 | 90.8 | 90.9 | 90.9 |
| FBS-vs-FBS: Starting field position (context), defense | 91.0 | 90.9 | 90.9 | 90.9 | 91.1 | 90.8 | 90.5 | 90.8 | 90.9 | 90.9 |
| FBS-vs-FCS: Opportunity creation, offense | 55.2 | 57.5 | 52.0 | 60.7 | 64.9 | 66.7 | 65.8 | 64.4 | 48.8 | 61.9 |
| FBS-vs-FCS: Opportunity creation, defense | 55.2 | 57.5 | 52.0 | 60.7 | 64.9 | 66.7 | 65.8 | 64.4 | 48.8 | 61.9 |
| FBS-vs-FCS: Finishing, game-drop rule, offense | 55.2 | 56.6 | 51.0 | 60.7 | 64.0 | 59.0 | 63.3 | 60.2 | 47.1 | 60.3 |
| FBS-vs-FCS: Finishing, game-drop rule, defense | 55.2 | 57.5 | 51.0 | 59.8 | 64.0 | 59.0 | 62.5 | 60.2 | 48.8 | 60.3 |
| FBS-vs-FCS: Finishing, November cumulative rule, offense | 50.5 | 54.0 | 50.0 | 59.8 | 62.3 | 48.7 | 43.3 | 47.5 | 40.5 | 47.6 |
| FBS-vs-FCS: Finishing, November cumulative rule, defense | 49.5 | 54.9 | 51.0 | 58.9 | 62.3 | 47.9 | 43.3 | 47.5 | 42.1 | 47.6 |
| FBS-vs-FCS: Starting field position (context), offense | 55.2 | 57.5 | 52.0 | 60.7 | 64.9 | 66.7 | 65.8 | 64.4 | 48.8 | 61.9 |
| FBS-vs-FCS: Starting field position (context), defense | 55.2 | 57.5 | 52.0 | 60.7 | 64.9 | 66.7 | 65.8 | 64.4 | 48.8 | 61.9 |

**Missing causes, FBS-vs-FBS offense.** `no_eligible_game` accounts for 1,341 rows (9.1%). Cumulative-rule finishing loses a further 3,205 rows to the cumulative rule itself; its coverage falls from 81–84% in 2015–2019 to 48–63% in 2021–2025. All missing causes by population and unit are in `coverage.json`, keys `...missing_causes`.

### Open research observation: known drives per team-game

Mean drives with known opportunity status per FBS offense team-game (FBS-vs-FBS games, all games of each season) declined across the development seasons. `denominators.json`.

| 2015 | 2016 | 2017 | 2018 | 2019 | 2021 | 2022 | 2023 | 2024 | 2025 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 12.19 | 11.99 | 11.97 | 11.93 | 11.63 | 11.43 | 11.45 | 11.40 | 11.20 | 10.97 |

This is **not yet evidence of a change in football tempo**. Drive coding by the provider, the eligibility and reconciliation rules, and data coverage could each move the number. Measurement consistency and coverage must be evaluated before any interpretation. The audit also does not test whether possession volume predicts scoring.

### Overtime discrepancy receipt

All 24 games of the pinned overtime-facts stage. The receipt certifies nothing and changes no label.

Rules applied: overtime is `yes` or `no` only when line scores are valid (at least four periods, equal length) and reconcile to the certified finals; extra periods without a tied regulation score are `undetermined`. Plays are "available" when any source holds a play after period 4 that is not an administrative row (`End Period`, `End of Half`, `End of Game`, `Timeout`). Sources: Silver `plays`, Silver `byplay`, and every mirrored raw Bronze `plays` capture (the most complete capture counts).

| Season | Game | Quarantine reason | Regulation / final total | Overtime occurred | Regulation recoverable | Overtime plays |
| --- | --- | --- | --- | --- | --- | --- |
| 2015 | 400756964 | `overtime_without_tied_regulation` | 52 / 52 | undetermined | undetermined | no |
| 2015 | 400763569 | `plays_exceed_line_scores` | 45 / 45 | no | yes | no |
| 2016 | 400869605 | `line_score_period_count_invalid` | – / 35 | undetermined | no | no |
| 2017 | 400941816 | `line_score_period_count_invalid` | – / 74 | undetermined | no | no |
| 2018 | 401012767 | `line_score_sum_mismatch` | 37 / 44 | undetermined | no | no |
| 2018 | 401013174 | `overtime_without_tied_regulation` | 69 / 69 | undetermined | undetermined | no |
| 2018 | 401015043 | `plays_missing_overtime` | 40 / 49 | yes | yes | no |
| 2021 | 401282246 | `plays_missing_overtime` | 48 / 54 | yes | yes | no |
| 2021 | 401309569 | `plays_missing_overtime` | 46 / 49 | yes | yes | no |
| 2021 | 401309857 | `plays_missing_overtime` | 48 / 55 | yes | yes | no |
| 2021 | 401310747 | `plays_missing_overtime` | 48 / 80 | yes | yes | no |
| 2022 | 401416568 | `plays_missing_overtime` | 46 / 53 | yes | yes | no |
| 2022 | 401416595 | `plays_missing_overtime` | 76 / 116 | yes | yes | no |
| 2022 | 401416608 | `plays_missing_overtime` | 76 / 82 | yes | yes | no |
| 2022 | 401426553 | `plays_missing_overtime` | 70 / 79 | yes | yes | yes |
| 2022 | 401426594 | `plays_missing_overtime` | 54 / 76 | yes | yes | no |
| 2022 | 401426602 | `plays_missing_overtime` | 62 / 82 | yes | yes | no |
| 2023 | 401520383 | `plays_missing_overtime` | 84 / 93 | yes | yes | no |
| 2023 | 401525549 | `plays_missing_overtime` | 72 / 92 | yes | yes | no |
| 2023 | 401525880 | `plays_missing_overtime` | 34 / 49 | yes | yes | no |
| 2023 | 401532445 | `plays_missing_overtime` | 34 / 57 | yes | yes | no |
| 2023 | 401532612 | `plays_missing_overtime` | 34 / 56 | yes | yes | no |
| 2024 | 401628324 | `line_score_period_count_invalid` | – / 31 | undetermined | no | no |
| 2025 | 401754618 | `plays_missing_overtime` | 40 / 47 | yes | yes | no |

| Fact | Yes | No | Undetermined |
| --- | --- | --- | --- |
| Overtime occurred | 17 | 1 | 6 |
| Regulation score recoverable | 18 | 4 | 2 |
| Overtime plays available | 1 | 23 | 0 |

- **All 24 games keep a valid final-score label.** A missing overtime play sequence never discards a certified final.
- Of the 17 games where overtime occurred, all have recoverable regulation scores and 16 have no overtime play in any source.
- Games `400756964` (2015) and `401013174` (2018) carry an extra 0–0 period without a tied regulation score and hold no overtime plays. The rules leave overtime `undetermined`; a human review would likely conclude none was played, but this contract does not decide that.
- Game `400763569` (2015) has one period-5 row in `plays`, an administrative `End of OT` marker, with four line-score periods.

**Additional read-only check, outside the pinned receipt: game `401426553` (2022).** The receipt reports overtime plays available from the Bronze source. A per-capture look at the same mirrored captures shows that only the older per-game export (`legacy_cfbd_export`, object `5a17c4d5…`, 192 plays, 12 after period 4) holds them. All seven CFBD recaptures of that game hold 147 plays and none after period 4, matching Silver and `byplay`. This check is not part of the hashed outputs.

**Consumer map** (as approved):

| Calculation | Needs | Games usable of 24 |
| --- | --- | --- |
| Final-score labels | Certified final points | 24 |
| Regulation-score targets | Fact 2 | 18 |
| Overtime-conditioned fits | Fact 1, plus fact 2 | 18 |
| Play-level overtime features | Fact 3 | 1 |

The shared overtime facts stage is unchanged. A new stage identity needs the owner's review and a dated amendment stating its meaning for both F3 and F5.

### Evidence

These are the original run's objects; the [corrective amendment](#corrective-amendment-2026-12-14) supersedes `denominators.json` and `input_hashes.json`.

Create-once outputs in the local research lab (`CFB_LAB_LOCAL_ROOT`), under `ratings-lab/v1/runs/`. Durable lab storage is not provisioned, so these exist on this machine only. Two runs from commit `b3b9bc8a` produced identical hashes.

| Object | SHA-256 |
| --- | --- |
| `possession-preflight-b3b9bc8a82fa/preflight.json` (stage) | `cb4ff44c3aafcfbb5c76ac69f990a19180b6dfacc852058245182beffa362cc9` |
| `.../coverage.json` | `cf5c66cc4c756649735b3dae63d5b8c22a111f886880f3bf29b89f3926055809` |
| `.../support.json` | `2352941a069e4aa0f6980fc6c5b4054e1c2351c858c69451b0fa5ace2f55dda2` |
| `.../denominators.json` | `29ededdb1410573e32a36b2e4c04a0a191a78b4ba17cc46a5dddf36afad64395` |
| `.../overtime_receipt.json` | `ca953292417e54220462ef2464877c4af43137d8387ec24069c92e2123f807f5` |
| `.../parity.json` | `843d14d1dd7da8bafa38f54fc34995dc51263e1d81a34179b0d56b6469e8eabc` |
| `.../input_hashes.json` | `56bfe47ec6d7873f45eb18e4dc1ef67da696329a92a12da80f24fa4c1844f161` |
| `possession-preflight-mirror-ac5a84993c005755/overtime-mirror.json` (159 Bronze captures, Silver plays refs) | `ac10baaa136c339c9bd547cc68e0493c4dc3323565f3d1977dd872f19dfcfe2b` |

**Checks:** rebuilt per-game values equal Increment 3's saved values and missing causes for 2015–2019 and 2021 (20,148 rows, 28 columns, exact). The receipt lists exactly the stage's 24 games.

### Implementation choices

- Rows are scheduled FBS team-games, the rows a forecast would need. FCS teams have no row.
- Season-to-date values are Increment 3's opponent-adjusted values.
- The runner imports Increment 4's game loader and the overtime builder's read-only Preview source; it edits neither.
- `mirror` added local create-once copies of Silver `plays` (2022–2025) and the raw Bronze captures of the 24 games.

### Decision pending

The owner decides on the overtime facts stage and on drafting the F3 team-score (T3) contract. Preliminary direction recorded 2026-12-14, **not an authorization to run anything**:

- use the game-drop finishing rule;
- keep defensive finishing closed;
- require an explicit early-season fallback that uses only information available at the forecast cutoff;
- keep the shared overtime facts unchanged for F3;
- keep possession volume an open research question, preferably investigated separately from underlying team strength.

## Corrective amendment, 2026-12-14

An Ultrareview of `ce79dcdf..cc2473d9` returned five findings. The owner approved fixing all five on 2026-12-14. Code and tests: commit `08c448d5`.

| Finding | Correction | Effect on the recorded results |
| --- | --- | --- |
| FCS offenses were counted in the FBS-vs-FCS rows of `denominators.json` | Only FBS offenses count. Both offenses of an FBS-vs-FBS game still count. | FBS-vs-FCS denominators were wrong and are corrected below. |
| A raw capture naming no game ID was skipped silently | `mirror` now stops and names the capture. | None: all 5,888 observations of the saved survey carry an ID. |
| The non-play row list was narrower than the repository's | Reuses the period markers and possession non-count types (adds `End of Regulation`, `Uncategorized`, `placeholder`). Penalties still count as evidence that a period was captured. | None: the overtime receipt is byte-identical. |
| Some setup work ran twice | Removed. | None. |
| A repeated `mirror` downloaded objects it already held | An existing copy is SHA-verified and not refetched; a mismatch fails. | None. |

`mirror` was not run again against the Preview lake, and its pinned stage is unchanged. The new missing-ID check was run read-only on the observation survey saved locally on 2026-12-14.

### Corrected evidence

Two runs from commit `08c448d5` produced identical hashes. The original stage `possession-preflight-b3b9bc8a82fa` is preserved, and the [table above](#evidence) still describes it.

| Object | Previous SHA-256 | Corrected SHA-256 |
| --- | --- | --- |
| `preflight.json` (stage `possession-preflight-08c448d5813e`) | `cb4ff44c3aafcfbb5c76ac69f990a19180b6dfacc852058245182beffa362cc9` | `f2e685ca6e0812db71d078db478a8215eadf56d5c4d64e6e9ef7ec226ab7263b` |
| `denominators.json` | `29ededdb1410573e32a36b2e4c04a0a191a78b4ba17cc46a5dddf36afad64395` | `12a623c8b9ea6a414e8a968add99eb9565dfdcaee8519a67211420ad4ad15642` |
| `input_hashes.json` | `56bfe47ec6d7873f45eb18e4dc1ef67da696329a92a12da80f24fa4c1844f161` | `f8c3551b63f43e1990a016d6e3e9fa9567ef30a32195ef1d983367ce5ca4f323` |
| `coverage.json`, `support.json`, `overtime_receipt.json`, `parity.json` | as recorded above | unchanged |

`input_hashes.json` differs only in module hashes: the runner's, and two repository modules now listed because the runner imports them. Input and stage-pin hashes are unchanged.

### FBS-vs-FCS denominators, previous → corrected

No FBS-vs-FBS value changed, so the known-drives trend above stands.

| Season | Team-games | Mean known drives | Mean opportunities | Team-games without opportunities | Finishing-poisoned team-games |
| --- | --- | --- | --- | --- | --- |
| 2015 | 210 → 105 | 10.58 → 10.47 | 4.20 → 5.70 | 12 → 1 | 7 → 4 |
| 2016 | 226 → 113 | 10.70 → 10.66 | 4.31 → 5.80 | 19 → 3 | 10 → 5 |
| 2017 | 196 → 98 | 10.57 → 10.46 | 4.35 → 5.69 | 14 → 2 | 4 → 2 |
| 2018 | 224 → 112 | 10.61 → 10.54 | 4.51 → 6.00 | 15 → 2 | 8 → 4 |
| 2019 | 228 → 114 | 10.42 → 10.39 | 4.31 → 5.85 | 13 → 1 | 5 → 3 |
| 2021 | 234 → 117 | 9.88 → 9.81 | 4.11 → 5.35 | 17 → 2 | 34 → 18 |
| 2022 | 240 → 120 | 10.03 → 10.03 | 4.12 → 5.44 | 14 → 0 | 54 → 29 |
| 2023 | 236 → 118 | 9.93 → 9.89 | 4.26 → 5.70 | 11 → 0 | 11 → 6 |
| 2024 | 242 → 121 | 9.87 → 9.78 | 4.04 → 5.45 | 16 → 0 | 17 → 9 |
| 2025 | 252 → 126 | 9.67 → 9.60 | 4.02 → 5.66 | 18 → 0 | 15 → 8 |

The coverage tables, support decisions, overtime counts and consumer map are unchanged.

**Validation:** focused tests, `make check`, `git diff --check` and `uv run mkdocs build --strict`; per-game parity with Increment 3 is exact in both corrected runs.
