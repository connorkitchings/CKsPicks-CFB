# Session: record probabilistic-modeling owner decisions and apply amendment 18

## TL;DR

- **Worked On:** Recorded the seven owner decisions from the probabilistic modeling research and applied protocol amendment 18 with two refinements.
- **Outcome:** Protocol contract entry appended, `protocol.yaml` keys added (no code reads that file), program Section 10 rewritten as decisions, backlog and research note updated. Documentation only.
- **Plan Contract:** `N/A (fast path)` (documentation and protocol record; no experiment ran)
- **Approval / Status:** Owner approved the plan. Committed on a worktree branch and merged into local `dev`; not pushed.
- **Blockers:** None.
- **Next:** After Sunday's automation window clears, integrate `origin/dev` and push.

**tags:** ["v6", "probabilistic", "protocol", "amendment-18", "decisions"]

## Context and Decisions

- Adoption: 95% season-week block interval excludes zero and gain at least 0.0025 log loss or 0.025 CRPS (the sigma-only MDE).
- Holdout: separate Holm family, at most 2 probabilistic finalists in total; F5-R excluded.
- Slope band 0.85 to 1.15 confirmed (baseline 1.059). FBS-vs-FBS headline; FCS display needs an FCS sigma and mean term.
- F5 waits for the F1 to F4 winner. G1 diagnostic-only. In-game win probability stays deferred.

## Files Modified

- `docs/plans/2026-11-12/02-offseason-research-protocol.md` — appended amendment entry (additions only)
- `conf/research/offseason_2027/protocol.yaml` — additions only; `targets`, `adoption`, `holdout_finalists` unchanged
- `docs/planning/v6-research-program.md` — Section 10, F5, G1, Phase 5, status
- `docs/research/probabilistic-modeling-2026-11.md` — closing line
- `docs/planning/offseason-2027-backlog.md` — deferral confirmed; section H moved below G
- `session_logs/2026-11-29/02-probabilistic-decisions-and-amendment-18.md` — this log

## Validation

- [x] `protocol.yaml` parses
- [x] Protocol `.md` and `.yaml` diffs are added lines only
- [x] `uv run mkdocs build --strict`
- [x] `git diff --check`

## Handoff Notes

- **Resume at:** Push step. Fetch `origin/dev`, integrate its 1 commit with `git rebase --rebase-merges origin/dev` or a merge (plain `git pull --rebase` flattens local merge commits), run `make check`, then push.
- **Watch out for:** No F5 or G1 run before the F1 to F4 winner and an approved contract.
