# Repeatable scoring signals

- **Status:** Draft. Preparation authorized December 2. Scoring waits for the verified December 13 final close and explicit owner approval.
- **Implementation log:** Pending. Commit locally on `dev` after validation.
- **Decision:** Identify inputs that predict future team performance well enough to justify a game-forecast experiment. Increment 4 declares its measurement arms after this brief reports. [Roadmap](../../planning/v6-roadmap.md) · [Adjusted-YPP diagnostic](../2026-11-19/adjusted-ypp-predictive-diagnostic.md)

## Common screen

Use 2015–2019 and 2021 FBS-involved regular-season observations, excluding 2020. Assemble forecast-week offense and defense snapshots with the point-in-time loader. The 2015 season builds initial training history. Earlier-season-fitted screening starts in 2016. Fit transformations and coefficients on strictly earlier seasons. Use only eligible later games for each rest-of-season response. Create target and input from disjoint games. Record games, teams, team-weeks, denominators and availability by season, completed-game stage, role and classification. Report FBS-vs-FBS as headline and FBS-vs-FCS separately.

Use matched rows in each paired comparison. Report week-to-week stability, held-out partial R² (one minus challenger squared-error sum divided by incumbent squared-error sum), and season contrasts. The incumbent for scoring is season-to-date opponent-adjusted points per possession. Apply opponent adjustment once. Report unmeasurable rows and their causes, including zero opportunities, unverified attribution and insufficient later games. Do not convert missing observations into evidence of poor performance. [Drive sample and definitions](../../modeling/offseason_totals_drive_sample.md)

| Input measured before the cutoff | Future target and comparator | What earns a later test |
| --- | --- | --- |
| Adjusted YPP, EPA per play and success rate, screened individually | Later adjusted offensive points per possession, and defensive points allowed per possession. Add one input to the scoring incumbent. | Positive held-out incremental predictive value with stability and coverage disclosed. |
| Opportunity creation (eligible drives with an inside-the-40 first down), finishing (credited points per opportunity), and starting field position | Later adjusted points per possession. Test each against the scoring incumbent on its own matched sample, with field position reported as context. | Repeatability and incremental information sufficient to separate opportunity creation from finishing. Report uncertain point attribution, denominator counts and missingness. |
| Turnover components | Later adjusted points per possession. Compare the incumbent and earlier turnover components, distinguishing giveaways and takeaways by unit. | A repeatable association beyond the incumbent; draft a controlled turnover-luck arm only from the observed evidence. |
| Clock tempo (eligible seconds per play) | Later possessions per game over earlier possession-count mean; then later scoring volume conditional on scoring efficiency and earlier possession count. | Incremental value for scoring after efficiency. Missing clock endpoints reduce coverage. Pace is secondary to scoring efficiency and opportunity. |

In the possession audit, earlier possession counts correlated +0.016 with final totals in 2016–2019 and 2021 and +0.048 in 2022–2025, for teams with at least three earlier games. The audit did not test clock tempo. These are historical findings, not metrics to recompute in this screen. [Baseline audit, step 3C](../2026-11-14/01-v5-baseline-audit-and-analysis-framework.md)

Reserve 2022–2025 for game-forecast comparisons. The screening window overlaps increment 1’s 2018, 2019 and 2021 evaluation seasons. Disclose this in the exposure record. No 2026 data enter screening. Predeclare measurement definitions and coverage/advance criteria in the execution contract before approval; disclose all screens and negative controls. A screen can nominate an input for one controlled game-level comparison. Adoption still requires the registered game-forecast evidence. Record inconclusive findings where instability or coverage prevents interpretation.

## Results

Pending. Record the ranked measurements, matched samples, uncertainty, coverage exceptions and decision for each candidate here. Link the detailed artifacts and ledger entries. Follow the [checkpoint workflow](../../planning/v6-checkpoints.md) and record the decision link on the roadmap.
