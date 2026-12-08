# Session: V6 increment 3 runner built ahead of the final close

## TL;DR

- **Worked On:** built and tested the Increment 3 runner, `scripts/research/repeatable_signals.py`, on a local branch while V6 scoring stays paused.
- **Outcome:** the runner implements the receipt 1 mirror (`mirror-silver`), receipts 2–5 (`preflight`), the power proxy (`power`) and the single look (`score`). It is tested on synthetic data only. Nothing was fitted on real data, no ledger look exists, and nothing was pushed.
- **Plan Contract:** [`docs/plans/2026-12-02/repeatable-signals-brief.md`](../../docs/plans/2026-12-02/repeatable-signals-brief.md)
- **Approval / Status:** ready for scoring approval. The owner approved building ahead of the close and holding scoring and pushes.
- **Blockers:** Preview lake credentials (`CFB_R2_PREVIEW_*`) are not available to this session, so receipt 1 has not run. The December 13 close and owner scoring approval are still pending.
- **Next:** run `mirror-silver` with Preview credentials, then `preflight` and `power`.

**tags:** ["research", "v6", "measurements", "runner"]

## Context and Decisions

- Increment 3 reads only 2015–2019 and 2021, so building it does not depend on 2026 data. The pause protects the weekly automation, which runs whatever is on `dev`. So this work stays on a local branch and is merged into local `dev` only, with no push.
- The runner reuses V5's play filter, possession ledger and adjuster, Increment 2's cutoff rule, neutral-site stage and plumbing, and the November sample's ledger audit helpers.
- Eight interpretations of contract text are recorded in the contract for owner confirmation before the declaration commit. The main one: final-score columns are read for reconciliation and the exclusion check only.

## Work Completed

- `scripts/research/repeatable_signals.py` and `tests/test_repeatable_signals.py` (35 tests), commit `609f25d3`.
- Contract status, implementation log and interpretations section; roadmap next-action note.

## Files Modified

- `scripts/research/repeatable_signals.py`: the runner.
- `tests/test_repeatable_signals.py`: synthetic tests, including play-level input/target disjointness, season guards, close-over-nominate and the `score` refusals.
- `docs/plans/2026-12-02/repeatable-signals-brief.md`: status, implementation log, interpretations.
- `docs/planning/v6-roadmap.md`: December 8 note.

## Validation

- [x] `uv run pytest tests/test_repeatable_signals.py tests/test_charts_module.py -q` (55 passed)
- [x] `make check` (all checks passed)
- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`

## Amendments and Blockers

- No contract rule changed. The interpretations await owner confirmation.

## Handoff Notes

- **Resume at,** in order:
  1. With Preview credentials: `zsh scripts/ops/with_preview_env.sh uv run python -m scripts.research.repeatable_signals mirror-silver` (`CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6`).
  2. From a clean tree: `uv run python -m scripts.research.repeatable_signals preflight`, then `power`. Record the receipts and proxy in the contract.
  3. After the verified December 13 close, owner confirmation of the interpretations and scoring approval: commit `conf/research/offseason_2027/repeatable_signals.json` (preflight stage key and SHA, module SHA), then run `score` once.
- **Watch out for:** `with_preview_env.sh` exports only database URLs and `CFB_ARTIFACT_ENV`. The `CFB_R2_PREVIEW_*` variables must already be set in the shell. Do not push `dev` while a weekly run is active.
