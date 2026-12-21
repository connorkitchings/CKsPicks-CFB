# V5 close-week replay defect and recommended production remediation contract

Status: **Defect record and recommendation only.** Operational V5, its releases, the release pipeline and the public record are unchanged. Nothing here is implemented; a production change needs its own contract and owner approval. Evidence: the [Week 14 parity audit](evidence/week14-parity-audit-2026-12-21.json), the [served digest audit](evidence/served-digest-audit-2026-12-21.json) and the [Week 14 root cause](v6-week14-parity-root-cause.md). Prediction and identity data only; no outcome or grade was read.

## What happens

1. A **close-week release** closes week N after its games. It rebuilds weeks 0 through N from the **latest schedule revision**, at each week's own pre-week cutoff, and marks the rows `timing_class = replay` (`src/cks_picks_cfb/season/prepare.py:50-55`, `:115-130`). The same release can also forecast week N+1.
2. The close-week parity check freezes only weeks `0..N-1`: `stable = completed_week - 1` (`scripts/pipeline/check_release_parity.py:543-556`). Week N's own predictions, grades and snapshots are free to change, and nothing checks the team identity or orientation of the replayed games.
3. Operational V5 has no neutral-site rule and its margin head has an intercept that acts as a home advantage, so **the forecast depends on which team a schedule revision labels "home"**. For game `401869534` (neutral-site conference championship) the labels changed between the pre-cutoff schedule (UCLA home, captured 2026-11-29 19:59 UTC) and later revisions (Indiana home). The UCLA-perspective margin moved by 8.1976 and the total by 0.4421 with no change to model, inputs or offset.
4. The replay release `49d16064` (activated in Preview 2026-12-06 23:30 UTC, after the game) carried the changed forecast, and every later release (`82cd9df4`, `0b05a41b`, `85c47f75`, `86927208`) inherited it. Grading settles each release's own predictions against that revision's finals (`prepare.py:154-160`, `grading.py:186-191`, `:265-266`; read as code only), so the **public grading prediction for that game is the replay forecast, not the forecast served before kickoff**.

## Scope of the defect found

- Orientation: 1 game of 445 changed orientation between the pre-cutoff and final-close schedules; 0 changed team ids; 0 changed `neutral_site`; 41 changed kickoff time (V5 does not use it).
- Forecast: 1 of 445 differs between the served-at-kickoff release and every final release, among the games whose served rows are retained (189 of 445; the rest are not checkable until the digest-verified rebuild in the remediation contract).
- Parity chain: the cited chain never covered week N's own predictions at close, so no check could have caught it.
- Retention: the 2026-12-07 prune did not export projection rows (its note reads "Projection rows are not exported; rebuild from run manifests in artifacts/season"), so the served rows of Weeks 9–12 cannot be inspected. Their digests survive and are authenticated.

## Why it matters

- The public record for a replayed game can differ from what was published before kickoff, and the record does not say so beyond `timing_class` and `completed_game_stage`.
- Any later study that takes the final release as "what V5 predicted" misstates the comparator for orientation-sensitive games.
- Score alignment keyed on `game_id` alone can pair a forecast built for one orientation with outcomes recorded for the other (addressed for Phase F in the [remediation contract](v6-provenance-identity-remediation-contract.md); not a production change).

## Recommended future production remediation contract (separate, not started)

Operational V5 must not change inside the Phase F work. A later contract should decide each of the following; the first two are protective and change no forecast.

1. **Identity diff gate at close.** Before a close-week release can activate, report and block on any change to `home_id`, `away_id`, `neutral_site` or kickoff between the schedule used by the currently active release and the new revision, for every week in `0..N`, unless a named acceptance record exists. Extend `check_release_parity.py` close-week mode accordingly.
2. **Preserve what was served.** Keep each week's served (`live`) prediction rows immutable and queryable beside any `replay` rows, with the orientation and schedule revision that produced them. Decide, as a policy, which of the two the public grading uses and say so on the record.
3. **Retention before prune.** Prune exports must include the prediction table rows (or at minimum the full `projection_checks` and prediction rows) of every release that served a kickoff. The loss of Weeks 9–12 rows was a consequence of the 2026-12-07 export omitting them.
4. **Orientation rule for neutral-site games.** Choose between (a) replay inherits the orientation of the release that served the game, and (b) a model change that makes the forecast symmetric at neutral sites. Option (b) is a V5 change and needs a separate data-first evaluation; option (a) is a pipeline rule only.
5. **Activation history completeness.** Retain the Production activation history in the repository (it was exported only through activation 15), so the serving release at any kickoff can be shown without a database read.

Each item needs an owner decision, its own tests and a Preview rehearsal before any Production activation. None is authorised by this note.

Status update (2026-12-21): the implementation of the [provenance and identity remediation contract](v6-provenance-identity-remediation-contract.md#implementation-results-2026-12-21) did not change this defect. It remains a separate future infrastructure initiative. The empty Production `season_release_history` read recorded there makes item 5 (retain the activation history in the repository) more urgent.
