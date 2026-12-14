# Session: Site review and V6 alternative research tracks design

## TL;DR

- **Worked On:** Explored Stratum CFB v2.0.0 and reviewed the November 2026 V6 modeling plans, V5 estimator code, baseline audit results, and Closed V6 tournament history to develop an alternative 3-track V6 research approach.
- **Outcome:** Created [`docs/research/v6-alternative-tracks-2026-11.md`](../../docs/research/v6-alternative-tracks-2026-11.md) (added to `mkdocs.yml`) specifying Track 1 (Unified Prior-Anchored Rating Solver), Track 2 (Composite Efficiency Signal), and Track 3 (Dedicated Pace + Efficiency Totals Model), including exact data requirements, code modules, ablation ladders, and protocol-aligned gates.
- **Plan Contract:** `N/A (fast path)` — documentation-only research design notes; complements existing plans without replacing them or authorizing any model/code/production change.
- **Approval / Status:** Owner-requested exploration and documentation on local `dev`; committed locally, not pushed.
- **Blockers:** None.
- **Next:** After the 2026-12-13 final regular-season close and 2026 holdout export, decide whether to execute this 3-track sequence (starting with a read-only R2 mirror of `6a-rebuild-w5-20261007-r2` observations/byplay/drives and a Track 1 `docs/plans/` contract) alongside or instead of the existing draft diagnostics.

**tags:** ["research", "v6", "methodology", "docs-only"]

## Context and Decisions

- Live state unchanged: Stratum CFB v2.0.0 on `main`, Week 13 close live, Neon Free plan watched (Production 750 MB / Preview 583 MB, ~900 MB Launch upgrade trigger), final regular-season close 2026-12-13.
- All three alternative tracks preserve the 2026-11-19 guardrails: strictly L1 (football-only), 2020 and postseason excluded, 2026 sealed as the one-shot confirmation holdout, FBS-vs-FBS headline population, and two-sided 95% season-week block bootstrap CI (+ game-level and team-clustered sensitivities).
- Key structural findings documented:
  - **Track 1:** Operational V5 separates unregularized 4-pass opponent adjustment (`_four_pass_context`) from an aggressive `EXPOSURE_K = 8.0` update and neutral `(0, 1)` fallback, explaining why V5 loses to preseason priors alone through Stage 3 and why P3's downstream bridge dummies gained +0.93 early MAE. A single prior-anchored weighted Ridge / MAP solver with tier-conditional priors fixes this upstream.
  - **Track 2:** V5 (`ppp` only) is noisy while Closed V6 (play-level only) dropped scoring and lost `-0.62` MAE in close games; combining `ppp` with deterministic `ypp` or `success_rate + explosiveness` inside or alongside the Track 1 solver addresses both weaknesses.
  - **Track 3:** Totals should decouple upstream from per-possession PPP into play/clock space (neutral-script `seconds_per_play` from Silver `drives`/`plays`, `plays_per_game`, `pass_rate`, looser-garbage efficiency, and static venue/seasonal context), with forecast-vintage weather kept as a modular overlay.

## Work Completed

- Completed `start-session` project initialization, git/worktree inspection, and safe `.env` verification.
- Reviewed Operational V5 estimator (`possession_intended_update.py`, `heads.py`), `ratings_lab` (`adjusted_game.py`, `priors.py`, `replay.py`, `corpus.py`, `measurements.py`, `reanchoring.py`), baseline audit (`2026-11-14`), methodology survey (`2026-11-19`), and draft diagnostics.
- Authored `docs/research/v6-alternative-tracks-2026-11.md` covering Tracks 1–3 and cross-track execution/power notes, and registered it in `mkdocs.yml`.

## Files Modified

- `docs/research/v6-alternative-tracks-2026-11.md` — new non-authoritative 3-track V6 alternative research design
- `mkdocs.yml` — added nav entry under `Research Notes`
- `session_logs/2026-11-24/01-v6-alternative-tracks-design.md` — this session log

## Validation

- [x] `.venv/bin/mkdocs build --strict` (passed cleanly after converting two `../../src/...` links to inline code paths)
- [x] `git diff --check` (clean)
- [x] `git status` verified; `docs/status.md` unchanged; no data or production paths touched

## Amendments and Blockers

- None.

## Handoff Notes

- **Resume at:** Session complete. Next decision point is after the 2026-12-13 final close and 2026 holdout export.
- **Watch out for:** Do not run any model candidate before 2026-12-13 or without a dedicated approved contract in `docs/plans/`. Local `dev` is committed only (not pushed); push only on explicit owner instruction.
