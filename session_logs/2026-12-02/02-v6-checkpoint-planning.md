# V6 increment checkpoints and replay preflight

## Work and decisions

The owner approved the [checkpoint workflow](../../docs/planning/v6-checkpoints.md), the [scores-only benchmark draft](../../docs/plans/2026-12-02/simple-benchmarks.md), the [measurement brief](../../docs/plans/2026-12-02/repeatable-signals-brief.md), and a baseline-only reproduction of the operational V5 totals.

The incremental planning changes are local to dev. S1 is the additive control, S2 the only challenger. The amended replay requires exact lineage, keys and counts, and a maximum absolute difference of 1e-9 points. Increment 3 screening uses 2015–2019 and 2021 after the contracted close and approval. Team-score results belong in the experiment contract, with a scientific decision and link on the roadmap.

## Validation and handoff

Verify the rendered roadmap links, strict documentation build, cross-references to historical audit figures, and whitespace. Record the baseline-only run in a separate evidence commit linked under [Preflight](../../docs/plans/2026-11-19/pooled-team-score-totals-diagnostic.md#preflight). Candidate execution starts from that receipt and the research contract.

## Completion after Codex stopped

Codex ran out of usage partway through this session. Claude Code completed it on branch `codex/v6-checkpoints` in `.worktrees/v6-checkpoints`. It linked each open foundation dependency on the roadmap to the first increment that needs it, named the artifact that increments 5–7 pass forward, updated the volume and comparison-forecast rows of the input inventory, and amended the benchmark draft with rating-gap damping inside the Elo margin-multiplier option and a disclosed pooled-FCS limitation with FBS-vs-FCS residuals reported by FCS opponent class.

Validation run for the documentation commit:

- `uv run mkdocs build --strict` passed. Its remaining INFO notices predate this session and none concern the changed pages.
- `git diff --check` and a trailing-whitespace scan of the new files were clean.
- Every relative link in the built roadmap, checkpoint, inventory, benchmark and signals pages resolves inside `site/`.
- Cited figures match the baseline audit: possession correlations +0.016/+0.048, total MAE 13.49/13.56, predicted-total spread 1.57, 2,998/3,483/8,520 games, 329/293 games in 2026 Weeks 0–6, and the 2.8e-14 repair reproduction.

The parity run and its tests are recorded in the separate evidence commit.

## Start here next session

Planning for increment 1, the pooled team-score experiment, is complete. The [contract](../../docs/plans/2026-11-19/pooled-team-score-totals-diagnostic.md) is approved for historical execution and its Preflight holds the passing V5 totals parity receipt (all 3,483 stored totals reproduced with zero difference). Work on `dev`, in this order:

1. **Declare before scoring.** In the contract, complete the "Before scoring" row of the [checkpoint workflow](../../docs/planning/v6-checkpoints.md): the primary metric (FBS-vs-FBS total MAE gain of S2 over V5), the expected location of any effect, the paired error-difference SD and the minimum detectable gain. Compute the last two with `scoring.block_bootstrap` and `scoring.mde` from `src/cks_picks_cfb/ratings_lab/scoring.py`, using season/week blocks under the research protocol. Pin the commit and protocol hash.
2. **Implement the S1/S2 runner.** Add a new script under `scripts/research/` that imports the verified 8,520-game frame and the V5 comparator from `scripts/research/verify_v5_total_replay.py` instead of duplicating them. Follow contract steps 3 and 4: two rows per game, home and away offsets as half the total offset plus or minus half the margin offset, ridge alpha 10, train-fold scaling, and S2 as `exp` of a linear signal. Test row pairing, role sign, offset reconstruction, S1 role terms summing to zero, an S2 shutout fixture, and earlier-only fits.
3. **Register and score.** Register the look with `ledger.append` from `src/cks_picks_cfb/ratings_lab/ledger.py` (local storage via `CFB_LAB_LOCAL_ROOT`), then score the 2018/2019/2021 window and the 2022–2025 window once. Record results in the contract's Results section and the decision on the [roadmap](../../docs/planning/v6-roadmap.md) row.
4. **Leave increments 2 and 3 alone.** The [benchmark](../../docs/plans/2026-12-02/simple-benchmarks.md) and [measurement](../../docs/plans/2026-12-02/repeatable-signals-brief.md) briefs remain drafts. Scoring either needs separate approval, and the measurement screen waits for the December 13 close.

## Session close

Both commits from `codex/v6-checkpoints` were fast-forwarded onto local `dev`: the documentation commit and the parity-receipt commit. The worktree was removed and the merged branch deleted. This section and the start-here steps above are the only files changed after the merge. No behavior, week state or selected run changed, so `docs/status.md` is unchanged.

Validation on `dev`: `uv run mkdocs build --strict` passed with no warnings, `git diff --check` was clean, and `uv run pytest tests/test_verify_v5_total_replay.py` passed (5 tests).

Blockers: none. Nothing is pushed. Push `dev` only when the owner says it is ready. Next step: step 1 of "Start here next session" above.
