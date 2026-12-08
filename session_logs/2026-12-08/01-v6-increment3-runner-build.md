# Session: V6 increment 3 runner built ahead of the final close

## TL;DR

- **Worked On:** built and tested the Increment 3 runner, `scripts/research/repeatable_signals.py`, ran preflight receipts 1–5 and the power proxy, and committed the pinned config, while V6 scoring stays paused.
- **Outcome:** the runner implements the receipt 1 mirror (`mirror-silver`), receipts 2–5 (`preflight`), the power proxy (`power`) and the single look (`score`). Receipts 1–5 passed, and the power proxy (incumbent arm only) is declared. No challenger was fitted, no ledger look exists, and nothing was pushed.
- **Plan Contract:** [`docs/plans/2026-12-02/repeatable-signals-brief.md`](../../docs/plans/2026-12-02/repeatable-signals-brief.md)
- **Approval / Status:** ready for scoring approval; the contract stays in that state until the single look. The owner approved building and preflight ahead of the close while holding scoring and pushes.
- **Blockers:** the December 13 close, owner confirmation of the interpretations, and owner scoring approval.
- **Next:** after the verified close and approval, run `score` once.

**tags:** ["research", "v6", "measurements", "runner"]

## Context and Decisions

- Increment 3 reads only 2015–2019 and 2021, so building it does not depend on 2026 data. The pause protects the weekly automation, which runs whatever is on `dev`. So this work stays on a local branch and is merged into local `dev` only, with no push.
- The runner reuses V5's play filter, possession ledger and adjuster, Increment 2's cutoff rule, neutral-site stage and plumbing, and the November sample's ledger audit helpers.
- Eight interpretations of contract text are recorded in the contract for owner confirmation before the declaration commit. The main one: final-score columns are read for reconciliation and the exclusion check only.

## Work Completed

- `scripts/research/repeatable_signals.py` and `tests/test_repeatable_signals.py` (35 tests), commit `609f25d3`.
- Contract status, implementation log, interpretations and Preflight results sections; roadmap next-action note.
- Pinned config `conf/research/offseason_2027/repeatable_signals.json`.
- Removed the stale Increment 2 worktree and its branch (`816cfa5c`), whose commits were already on `dev`.

## Files Modified

- `scripts/research/repeatable_signals.py`: the runner.
- `tests/test_repeatable_signals.py`: synthetic tests, including play-level input/target disjointness, season guards, close-over-nominate and the `score` refusals.
- `docs/plans/2026-12-02/repeatable-signals-brief.md`: status, implementation log, interpretations.
- `docs/planning/v6-roadmap.md`: December 8 note.
- `conf/research/offseason_2027/repeatable_signals.json`: Silver mirror stage, preflight stage and runner SHA-256 for `score`.

## Validation

- [x] `uv run pytest tests/test_repeatable_signals.py tests/test_charts_module.py -q` (55 passed)
- [x] `make check` (all checks passed)
- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`
- [x] Preflight receipts 1–5 and the power proxy on real data (see below)

## Preflight

- The owner ran `mirror-silver` with Preview credentials (stage `b4713213…`). `preflight` at `e33afbc0` passed receipts 2–5 (stage `640f068e…`), with exact ledger parity in every season. `power` gave minimum detectable partial R² of 0.102 (offense) and 0.089 (defense). The results are in the contract's Preflight results section, and the pinned config is committed.

## Amendments and Blockers

- No contract rule changed. The interpretations await owner confirmation.

## Handoff Notes

- **Resume at,** in order:
  1. Verify the December 13 close and update `docs/status.md`.
  2. Get owner confirmation of the interpretations and scoring approval.
  3. From a clean tree at the config commit: `CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6 uv run python -m scripts.research.repeatable_signals score`, once.
- **Watch out for:** `with_preview_env.sh` exports only database URLs and `CFB_ARTIFACT_ENV`. The `CFB_R2_PREVIEW_*` variables must already be set in the shell. Do not push `dev` while a weekly run is active.
