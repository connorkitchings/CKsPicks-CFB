# Session: V6 Phase F readiness review

## TL;DR

- **Worked On:** Verified the frozen Phase F state, explained the empty Production history read, fixed the readback tool's target verification, bounded the Week 7 website cutover, sized the Weeks 9 to 12 recovery, designed a prior-weeks-only input policy, and reduced the path to declaration to owner decisions D1 to D6.
- **Outcome:** Review written: [`docs/plans/2026-12-21/v6-phase-f-readiness-review.md`](../../docs/plans/2026-12-21/v6-phase-f-readiness-review.md). Gate v2 unchanged (189 of 445 proven); declaration stays blocked. Nothing scored, declared, pushed, or read from Production, Preview or R2.
- **Approval / Status:** Plan approved by the owner; merged to local `dev` only (see Work).
- **Blockers:** Owner decisions D1 to D6. Two Week 7 games were never served, so 445 of 445 is impossible under amendment 24 without D1.
- **Next:** Owner rules on D1 to D6; Codex retrieves sealed bytes after D3; register the F4 policy after D4.

**tags:** ["research", "phase-f", "v6", "readiness", "provenance"]

## Disclosures

- Searches were outcome-filtered. **However**, a `grep` of `docs/status.md` for the live release id printed two long lines that contain the Week 15 game's final score, the V5 final regular-season record, and cumulative V5 records through Weeks 8 to 10. These are incumbent V5 results on games inside the 445-game population; no candidate result, no per-game Week 7 to 14 result and no V6 grade was seen. This contradicts the plan's statement that no Week 7 to 15 result would be seen; it is recorded as decision D6.
- The Production history, Preview, R2 and the external drive were not touched. Invariant checks read only the lab root `/Users/connorkitchings/cfb_ratings_lab_v6/output`.

## Work

- The worktree helper branched from `origin/main`; the branch was reset to `dev` (`add71306`) and renamed `connor/v6-phase-f-readiness`.
- Invariants at start: ledger 13 entries and head `44a22a3d…`, forecast parquets `5f9fc3f6…` and `a14b4e58…`, fit manifests `68867e9c…` and `c52287d1…`, inputs manifest `edda1b11…`, protocol pins equal, no `phase-f/` directory.
- Delegated to a `worker-large` agent: readback tool target verification (identity by role, read-only state, active-release anchor and activation readback anchor; investigated facts moved to a `findings` block) and its synthetic tests. Commit `95b3ce17`.
- Cutover bound from local git: first `main` merge containing the release-context reader is `1fd3afca` (2026-10-15T02:14Z); PR #7 merged 03:31Z; no Week 7 kickoff falls in that window.
- Review document written with the F1 to F5 findings, the matrix, decisions D1 to D6, a draft-only D1 text (443 games, unregistered) and the Codex handoff. Unresolved items are marked (full legacy CSV hash, R2 keys).
- Pointer added to the remaining-blockers section of the provenance contract.

## Next session (resume point)

1. Owner decisions D1 to D6.
2. After D5: run the readback tool once through `scripts/ops/with_production_pipeline_env.sh` (anchor approved-set widening needed for prediction columns).
3. After D3: Codex fetches the 30 sealed objects with receipts.
4. After D4: register the F4 policy, then rebuild Weeks 9 to 12 in the sealed process.
