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
