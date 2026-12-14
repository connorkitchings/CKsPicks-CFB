# Session: probabilistic modeling research (read-only probes and planning)

## TL;DR

- **Worked On:** Research on calibrated win probability, score distributions and simulation, plus read-only probes on the Operational V5 regular-season replay (2022 to 2025).
- **Outcome:** Added the research note and probe script, added family F5 and diagnostic G1 to the V6 program, drafted protocol amendment 18 (not applied) and deferred in-game win probability to the backlog. No model, configuration, schema, web, data-lake or production change.
- **Plan Contract:** `N/A (fast path)` (research and documentation; every F5 experiment still needs its own contract)
- **Approval / Status:** Owner approved the plan. Committed locally on `dev`; not pushed (local `dev` is 5 ahead and 1 behind `origin/dev` on the Week 13 to 14 close day).
- **Blockers:** None. Open owner decisions are in the program document, Section 10.
- **Next:** Owner reviews amendment 18 and the Section 10 decisions.

**tags:** ["v6", "probabilistic", "win-probability", "research", "protocol"]

## Context and Decisions

- Comparator is Operational V5. The input file's SHA-256 matched the audit prefix `5651b023a440838b`, and the script reproduced margin MAE 13.34 over 2,998 FBS-vs-FBS games before any probe.
- Anything fit on earlier seasons is expanding-window (2023 on 2022, and so on) and scored on 2023 to 2025 only (n = 2,264 decisive FBS-vs-FBS games).
- No 2026 file, postseason game, 2020 season, market line or `step4b` holdout result was opened.

## Findings

- Stored `Phi(mu/sigma)` probabilities are slightly conservative: slope 1.06, 90% coverage 92.4%, log loss 0.561 (constant forecast 0.678). Platt and temperature recalibration give no out-of-sample gain.
- FCS-involved games are badly calibrated under the pooled sigma (log loss 0.210 against 0.163 for a constant forecast).
- Residual spread is larger early in the season (about 19 against 16); a simple stage-and-gap binned sigma is inside its minimum detectable effect.
- Margin of 3 or less has 17.5% observed mass against 12.4% under the Gaussian; home and away errors are nearly uncorrelated (-0.011); margin and total errors couple at large predicted gaps (0.19) and in overtime (+8.9 points of total residual).
- Play and box-score fields are complete for 2022 to 2025 except `ppa` (about 75%) and 2025 timeouts (94.1%); CFBD postgame win probability has near-full coverage.
- External research was thin: many primary pages were blocked, so most claims are tagged `[PH]` or `[S]`.

## Work Completed

- Wrote `scripts/research/run_probabilistic_probes.py` (read-only; `--check` and `--p5` modes) and ran it; the JSON reports are in `~/cfb_ratings_lab_v6/output/probabilistic-probes-2026-11-29/` (outside the repository).
- Wrote `docs/research/probabilistic-modeling-2026-11.md`.
- Edited the V6 program (F1 stretch arm, F3 joint score deliverable, F4 now blending only, new F5 and G1, mapping table, owner decisions).
- Appended proposed amendment 18 to the protocol (append-only; `protocol.yaml` untouched).
- Added the backlog entry, nav entry and scripts README entry.

## Files Modified

- `scripts/research/run_probabilistic_probes.py` — new probe script
- `docs/research/probabilistic-modeling-2026-11.md` — new research note
- `docs/planning/v6-research-program.md` — F5, G1 and decisions
- `docs/plans/2026-11-12/02-offseason-research-protocol.md` — appended proposed amendment 18
- `docs/planning/offseason-2027-backlog.md` — deferred in-game win probability
- `mkdocs.yml`, `scripts/research/README.md` — nav and README entries
- `session_logs/2026-11-29/01-probabilistic-modeling-research.md` — this log

## Validation

- [x] `uv run python scripts/research/run_probabilistic_probes.py --check` (2,998 games, MAE 13.34, hash matches)
- [x] `ruff check` and `ruff format --check` on the probe script
- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`
- [x] Protocol diff shows only added lines; `protocol.yaml` unchanged

## Amendments and Blockers

- Amendment 18 is drafted, not applied.

## Handoff Notes

- **Resume at:** Owner review of Section 10 of the program document.
- **Watch out for:** No candidate runs before the 2026-12-13 close and an approved contract. Do not push `dev` without first reconciling the 1 commit it is behind `origin/dev`.
