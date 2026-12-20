# Session: E2 look 13 machinery and outcome-blind validation

## TL;DR

- **Worked On:** Execution contract, scoring/runner/rehearsal modules with tests, outcome-blind preflight and synthetic-outcome rehearsal for E2 look 13.
- **Outcome:** 239 tests pass and `make check` passes; preflight is byte-identical on two runs; the full-scale rehearsal on the real pregame structure passes every case; the ledger still holds 12 looks.
- **Plan Contract:** [`e2-look13-execution-contract.md`](../../docs/plans/2026-12-20/e2-look13-execution-contract.md); record [`e2-look13-readiness.md`](../../docs/plans/2026-12-20/e2-look13-readiness.md).
- **Approval / Status:** Implemented-ready. Declaring, registering and scoring look 13 need separate owner approval.
- **Blockers:** None. Next: the owner decides on `declare --authorized`.

**tags:** ["research", "e2", "look13", "preparation"]

## Decisions

- The contract file's status was not edited after the implementation commit: the preflight stage records the contract's SHA-256, so editing it would force a new preflight at a new commit. "Implemented-ready" is recorded in the readiness record and the plans index instead.
- Amendment 16 "clears" convention (per metric: positive lower bound of the 95% season-week block interval of V5 loss minus fit loss, no season worse than 0.10, weeks ≤ 4 not worse) follows the contract text; it is reported only.
- Only the null scenario was rehearsed at full scale; positive branches are covered at toy scale.
- `dev` moved during the session (an unrelated docs commit), so the branch was merged with `--no-ff` (`2261e345`).

## Validation

- `uv run pytest tests/research/test_e2_look13*.py tests/research/test_e2_supplement*.py tests/research/test_e2_synthetic.py -q`: 239 passed; 111 look 13 tests passed again after the merge.
- `make check` passed (ruff, contracts, full pytest, mkdocs strict, web lint/typecheck/build, noon-dispatch tests); `git diff --check` clean.
- Preflight stage `e2-look13-preflight-180614700542` (SHA-256 `9ff0f8dcc9c48b36799387b3b1f0f70abef18294e4bbdd9ae865f3db1b46fc29`) is identical on two runs.
- Full-scale rehearsal receipt: `/Users/connorkitchings/cfb_ratings_lab_v6/work/e2-look13/rehearsal/receipt.json` (all cases passed; canonical ledger still 12 looks; `conf/` unchanged).

## Blockers

None. Look 13 is not declared, registered or scored.

## Next Step

Owner decides on the declaration gate. Exact commands and authorization wording are in the readiness record. Before the scoring gate, confirm the 2,998-game count with an outcome-free (`season`, `game_id`) projection, because the headline loader asserts it after look 13 is registered. Any edit to a hashed module after the declaration commit invalidates the declaration.

## Files Modified

- `scripts/research/e2_look13_scoring.py`, `e2_look13.py`, `e2_look13_rehearsal.py` and three test files under `tests/research/` — new.
- `docs/plans/2026-12-20/e2-look13-readiness.md` — new; `docs/plans/index.md` — row updated.
