# V6 increment 1: pooled team-score totals scored

## Work and decisions

The 2015–2025 (no 2020) historical data did not need preparation for increment 1. The local research mirror at `CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6` already holds the hash-pinned inputs, and the December 2 replay reproduced every stored V5 total. The open data items (overtime quarantines, durable lab bucket, measurement screen) gate later increments.

Work ran on branch `connorkitchings/v6-increment1-scoring` in `.worktrees/connorkitchings-v6-increment1-scoring`, cut from local `dev`. Three steps, in order:

1. **Declaration before any candidate fit.** The [contract](../../docs/plans/2026-11-19/pooled-team-score-totals-diagnostic.md) now holds a December 3 declaration. It covers:
   - the primary metric: FBS-vs-FBS total MAE gain of S2 over V5
   - power, estimated from a proxy (V5 versus the training mean on the 2,199 selection-window games): paired SD 1.913, block SE 0.0333, minimum detectable gain 0.093 at the selection sample and 0.080 projected to 2,998 games, both below the 0.20 threshold
   - a predicted high-forecast-total slice
   - explicit advance, close and inconclusive rules
   - the consequence of a win: comparison with the simple benchmark only
   - the protocol hash
2. **Runner.** `scripts/research/pooled_team_score_totals.py` reuses the verified V5 loader. The frame-building step moved out of `scripts/research/verify_v5_total_replay.py` into a new `load_baseline_frame`, and replay parity stayed at 0.0 (recorded in Preflight). The runner has two subcommands:
   - `power`: fits no candidate and writes nothing.
   - `score`: refuses to run from a working tree with uncommitted changes. For the headline window it first checks V5 total and margin parity. It then registers the ledger look before fitting any candidate, and writes create-once outputs.

   Synthetic tests are in `tests/test_pooled_team_score_totals.py`.
3. **One look per window** from commit `52fe2582` (declaration plus tested runner): ledger look 1 for 2018/2019/2021 and look 2 for 2022–2025. The ledger is protocol `offseason_2027_v1`, family `v6_pooled_team_score_totals`. This is the first ledger chain in the local mirror.

Design note: the per-team offsets are small adjustments (mean about 1.7 points, minimum 0), and the intercept carries the scoring level. So S2 is `offset + exp(linear)`. `offset × exp(linear)` would be degenerate for zero offsets.

## Result

**S2 is inconclusive, so it is deferred.**
- **FBS-vs-FBS gain over V5:** +0.145 on the selection window (block 95% +0.065 to +0.224) and +0.225 on the headline window (+0.135 to +0.314). That misses the advance rule, which needs at least 0.20 on both windows, and the close rule.
- **S1, the additive control:** matched or beat S2 (+0.134 and +0.287), so the gain does not come from the multiplicative link. S1 is kept as a reference result.
- **S1 against Step 4C's F2:** S1's team-row fit beats published F2 by 0.113 (selection) and 0.304 (headline). The experiment leaves open how much of that came from the fitting objective, scaling or effective regularization. Venue is not a difference: V5's `home_host` and `venue_unknown` are constants in the pinned frame and drop out of S1's design, and F2 used only `off_sum` and `def_sum`. (Corrected December 3; an earlier contract sentence said S1 also drops the venue terms.)
- **Declared slice:** the high-forecast-total prediction was not supported; the gain was smaller inside the slice.
- **Where the arms lose:** both are worse than V5 on FBS-vs-FCS games and on individual team scores.

Full tables are in the contract's [Results](../../docs/plans/2026-11-19/pooled-team-score-totals-diagnostic.md#results). The decision and both exposure rows are on the [roadmap](../../docs/planning/v6-roadmap.md).

## Validation

- `uv run pytest tests/test_pooled_team_score_totals.py tests/test_verify_v5_total_replay.py tests/ratings_lab/test_ledger.py`: 57 passed.
- `CFB_LAB_LOCAL_ROOT=~/cfb_ratings_lab_v6 uv run python -m scripts.research.verify_v5_total_replay`: maximum difference 0.0 after the refactor.
- **Saved outputs only, no re-run:**
  - counts: 3,483 / 2,998 headline, 2,542 / 2,199 selection
  - all predictions finite
  - `ledger.read_all` verifies the chain, with two looks pinned to `52fe2582`
  - runner, loader and the 17 input hashes match each ledger entry
  - all eight output and ledger SHA-256 values in the contract match the files on disk
- **Runtime warnings:** the NumPy `matmul` warnings printed during the runs are false alarms from the Apple Accelerate build. All values are finite, and a pure-Python team-clustered SE matched the library to 1e-16.
- `uv run ruff check .`, `uv run mkdocs build --strict` and `git diff --check` were clean.

## Start here next session

Review Increment 2's [benchmark contract](../../docs/plans/2026-12-02/simple-benchmarks.md) for scoring approval. It is ready: one frozen configuration each for ridge and Elo, warm-up 2015–2017, and five preflight receipts required before either look. Increment 1 has no authorized next look; any S1-led follow-up needs a dated declaration before 2018–2025 are reused. Increment 3 waits for the December 13 close and owner approval. Nothing is pushed.
