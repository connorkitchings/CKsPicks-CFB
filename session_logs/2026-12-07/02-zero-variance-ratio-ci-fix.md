# Session: Fix the failing CI run on `dev` (zero-variance design-effect ratio)

## TL;DR

- **Worked On:** The red CI runs on `dev` after the V6 research push (push run `47850371535` and the run for the open `dev` pull request, `47850384198`, both on `f3f361f5`).
- **Outcome:** Commit `ce6623cb` fixes it, and both CI runs on that commit passed: push run `47853678019` and pull-request run `47853693689`.
- **Plan Contract:** `N/A (fast path)`
- **Approval / Status:** The owner approved the plan in session and confirmed the result ("All set").
- **Blockers:** None
- **Next:** No follow-up is required. The optional hardening of the local pre-push gate is described under Handoff Notes.

**tags:** ["ci", "ratings-lab", "fast-path"]

## Context and Decisions

- The only blocking failure was `tests/test_simple_benchmarks.py::test_population_metrics_remove_ties_before_probability`, which raised `RuntimeWarning: invalid value encountered in scalar divide` at `src/cks_picks_cfb/ratings_lab/scoring.py:237`. In that test every arm makes identical predictions, so the paired gains are all zero, `game_se` is 0, and `design_effect_se_ratio` computed 0/0.
- CI runs pytest with `-W error` (`.github/workflows/ci.yml`), which turns warnings into failures. The local pre-push gate runs pytest without that flag, so the failure did not show up locally. The test arrived with `eea0bae7` (the simple-benchmark runner) and had not been through CI before.
- Fix chosen: return NaN explicitly when `game_se` is 0. numpy already produced NaN there, so the value and the recorded benchmark results are unchanged; only the warning is gone.
- No fix needed for the other red runs:
  - Weekly season update runs `47676415804`, `47715101014` and `47744699305` failed with `DiskFull`. The Neon prune ([01-neon-release-prune.md](01-neon-release-prune.md)) and the successful dispatch `47844235157` resolved that.
  - Near-kickoff capture run `47448282703` failed by design: the check that quoted games match scheduled games found only 3 of 4, which makes the backup slot retry. The later slots succeeded.
  - "Web dependency audit (non-blocking)" uses `continue-on-error` and was already red on the last green run.
- Left unchanged: `scripts/research/run_probabilistic_probes.py:372` has the same `block_se / game_se` division, but no test reaches it.

## Work Completed

- Added the zero-variance guard to `paired_summary`, plus a test that fails on any warning.
- Created a worktree from `origin/dev`, committed `ce6623cb` there, and pushed it to `dev`; the pre-push Python checks passed. Removed the worktree and branch afterwards and fast-forwarded local `dev`.

## Files Modified

- `src/cks_picks_cfb/ratings_lab/scoring.py`: `design_effect_se_ratio` is NaN when `game_se` is 0.
- `tests/ratings_lab/test_scoring.py`: new `test_paired_summary_zero_variance_reports_nan_ratio_without_warning`.

## Validation

- [x] `PYTHONPATH=src:. uv run pytest tests/ratings_lab/test_scoring.py -q -W error`: passed.
- [x] `PYTHONPATH=src:. uv run pytest tests/test_simple_benchmarks.py::test_population_metrics_remove_ties_before_probability -q -W error`: passed.
- [x] `uv run ruff format --check` and `uv run ruff check` on both files: clean.
- [x] Pre-push hook (Python checks): passed.
- [x] CI push run `47853678019` and pull-request run `47853693689`: `success`.
- [x] `git diff --check`: clean.

## Amendments and Blockers

- On macOS, running `tests/test_simple_benchmarks.py` locally with `-W error` fails three ridge tests (`test_score_early_then_headline_registers_looks_and_writes_outputs`, `test_score_headline_without_early_look_refuses_before_append`, `test_score_ledger_family_not_gaining_entry_raises_before_fit`) with "divide by zero encountered in matmul" at `scripts/research/simple_benchmark_models.py:320`. The local numpy (2.2.6) uses Apple's Accelerate math library, which raises these warnings falsely. The tests pass in CI on Linux, so this is a local-only issue unrelated to the change.

## Handoff Notes

- **Resume at:** Session complete.
- **Watch out for:** The local pre-push pytest still runs without `-W error`, so a failure caused only by a warning can still pass locally and fail in CI. Adding the flag would first require handling the false Accelerate matmul warnings on macOS.
