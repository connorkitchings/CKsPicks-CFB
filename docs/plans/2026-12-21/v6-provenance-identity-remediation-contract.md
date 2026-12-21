# V6 Phase F provenance and identity-alignment remediation contract

Status: **Implemented 2026-12-21 (code and amendment 24 registered; declaration blocked).** See [Implementation results](#implementation-results-2026-12-21). Originally proposed as follows: **Proposed, not implemented.** Planning only: nothing was scored, the declaration was not built, no frozen artifact changed, no outcome was read and nothing was pushed. Branch `connor/v6-provenance-remediation-contract`. Builds on the [Week 14 parity root cause](v6-week14-parity-root-cause.md) (Codex accepted its finding) and the [pre-declaration remediation](v6-pre-declaration-remediation.md).

Evidence added by this planning step: [`evidence/served-digest-audit-2026-12-21.json`](evidence/served-digest-audit-2026-12-21.json), produced by `scripts/research/phase_f_served_digest_audit.py` (local files only, no database access). The close-week replay defect is written up separately in [v5-close-week-replay-defect.md](v5-close-week-replay-defect.md).

## Owner decisions this contract implements

| # | Decision | Implemented by |
|---|---|---|
| 1 | The Production release active at each week's first kickoff is the proposed operational comparator, documented as a prospective protocol clarification before scoring | Task 1 |
| 2 | Identity-keyed outcome alignment, and the complete team identity frame bound into the declaration, with stable numeric team ids beside canonical names | Tasks 3 and 4 |
| 3 | Keep all 445 games; document the accidental Week 15 exposure and its timing; preserve frozen forecasts, thresholds and candidate definitions | Task 1 (note) and invariants |
| 4 | Accept verified activation-readback-hash equivalence conditionally: the prediction table digest must be covered and retained Preview rows must reproduce the registered digest | Task 2 and the findings below |
| 5 | Final-release evidence alone is not proof of historical served-forecast parity | Task 2 (tier rules) |

## New findings that change the evidence picture

Everything below was recomputed locally in this step (no database access) and is reproduced by `phase_f_served_digest_audit.py`.

1. **What `projection_checks` covers.** `season_releases.projection_checks` holds, for each served table, `{rows, sha256}`, where the digest is the repository's own `projection_check` (`src/cks_picks_cfb/season/release.py:282-297`): a SHA-256 over every full row of `season_release_predictions` for that release (sorted, normalised, without `release_id` and `environment`). So the **prediction table digest is covered**, but it covers the entire served row, not only the margin and total: market lines, leans, edges, snapshot ids, `run_id`, model-version strings and `created_at` are all inside it. The activation readback hash is the SHA-256 of the canonical `projection_checks` (`release.py:887-889`), so one readback hash binds every table's digest.
2. **Codex's irrecoverable classification applies to rows, not to digests.** The four Week 9–12 releases (and every other Production serving release) have their prediction digests retained in the repository in `session_logs/2026-12-07/01-neon-release-prune-export.json`, and for each one the canonical hash of the retained `projection_checks` equals that release's Production activation readback hash. They are authenticated, not merely recorded:

   | Production release | Serves | Predictions rows | Digest (first 8) | Canonical checks hash equals activation readback |
   |---|---|---|---|---|
   | `d0272a48` | Week 7 | 388 | `c62e6bb8` | yes |
   | `2cdf8916`, `12515832` | Week 8 | 444 | `8ba2cd03`, `be358f44` | yes |
   | `ba909ab9`, `923f3c7b` | Week 9 | 500 | `6ea88448`, `0aff4fd7` | yes |
   | `3921681d` | Week 10 | 562 | `5872f5fb` | yes |
   | `5d50a63e` | Week 11 | 629 | `bd2f8df3` | yes |
   | `0a435fd6`, `06917363` | Week 12 | 695 | `662aae40`, `607c0cb5` | yes |
   | `c660d8c8` | Week 13 cutoff | 764 | `35d6bcc3` | yes (2026-12-13 export metadata) |
   | `8b2ab3d1` | Week 13 | 764 | `fba47e99` | yes (local CSV) |
   | `98cfabfd` | Week 14 | 773 | `6986240c` | yes (Preview metadata `07cfc7c7…` equals both environments' readback) |

   The Preview twins of the Week 10–12 releases carry digests equal to Production's. The rows themselves for Weeks 9–12 are gone; digests alone cannot verify a margin.
3. **Retained rows reproduce registered digests.** Recomputing the predictions digest from retained rows with the repository function reproduces the registered digest exactly for: the local candidates `d0272a48` (equals Production), `12515832` and `2cdf8916` (both equal Production's), `58b22e1d`, `7a59b8a9`, `a45c8f0d`, `ac3d6668` and `b1e0ac13` (equal their Preview digests); and from the prune CSVs for `c660d8c8` (764 rows) and `8b2ab3d1` (764 rows), both in Production and Preview, and for Preview `98cfabfd` (773 rows). The recomputation therefore works on the retained rows, and the `7a59b8a9` Week 9 candidate, which Production did not serve, produces a different digest (`b5d27979` against the served `923f3c7b`'s `0aff4fd7`), so it is **not** digest-equivalent to what Production served.
4. **The literal "served at the cutoff" never yields the week's own forecast for Weeks 9–15.** Production's active release at each registered cutoff is the previous week's release, because the new release is activated minutes to hours after the cutoff:

   | Week | Release active at cutoff | Release active at first kickoff | Games whose own-kickoff release differs from the first-kickoff release |
   |---|---|---|---|
   | 7 | none (pre-first-activation) | none for 4 games, `d0272a48` for 55 | 4 have no release in the chain |
   | 8 | `2cdf8916` | `12515832` | 0 of 56 |
   | 9 | `ba909ab9` | `923f3c7b` | 0 of 56 |
   | 10 | `923f3c7b` | `3921681d` | 0 of 62 |
   | 11 | `3921681d` | `5d50a63e` | 0 of 67 |
   | 12 | `0a435fd6` | `06917363` | 0 of 66 (the 6-minute rollback to `5d50a63e` on 2026-11-18 contains no kickoff) |
   | 13 | `c660d8c8` | `8b2ab3d1` | 0 of 69 |
   | 14 | `8b2ab3d1` | `98cfabfd` | 0 of 9 |
   | 15 | `98cfabfd` | unresolved | unresolved (see gaps) |

   Using each game's own kickoff instead of the week's first kickoff changes the serving release for **zero** games where a release is defined. Midweek activations before a week's first kickoff (Week 8 had three, Week 9 two) are all absorbed by the first-kickoff rule; the only difference between readings is the literal-cutoff one.
5. **Week 14's own-kickoff release is `98cfabfd` for all nine games, with a code-derived bound.** A Production activation requires a verified Preview activation of identical checks (`_preview_proof`, `release.py:798-845`). Preview activated `49d16064` at 2026-12-06 23:30:38 UTC, after the last Week 14 kickoff (2026-12-06 01:00 UTC), so Production cannot have activated it earlier.
6. **Week 15 is not resolved.** Production activations after number 15 are not retained locally. The Week 15 game kicked off 2026-12-12 20:00 UTC; the candidates are `98cfabfd` (which holds no Week 15 forecast) and `49d16064` (revision `w15_v1`, which does). Production's activation time for `49d16064` decides it.

## Evidence hierarchy (for the parity gate)

Parity of the reconstructed V5 against the forecast served at kickoff is graded per week by the strongest tier available. Only tiers 1–3 count as proven.

| Tier | Meaning | Counts as proven? | What the gate checks |
|---|---|---|---|
| 1 | Direct retained Production prediction rows | Yes | Rows read from a retained Production export; recomputed predictions digest equals the registered digest; registered digest authenticated (canonical `projection_checks` hash equals an activation readback hash); reconstruction equals the rows at 1e-9 |
| 2 | Digest-verified equivalent Preview rows | Yes | Retained Preview or candidate rows reproduce the registered Production predictions digest, or their canonical `projection_checks` hash equals the Production activation readback hash; reconstruction equals the rows at 1e-9 |
| 3 | Reconstructed predictions verified against a historical Production digest | Yes | A rebuilt full `season_release_predictions` row set whose recomputed digest equals the authenticated Production digest; reconstruction equals the rebuilt rows at 1e-9 |
| 4 | Reconstruction without independent verification, including equality with the final release only | **No** | Reported as an evidence gap; the week stays UNRESOLVED unless the owner accepts the exception by name in the declaration |

Current standing per week, against the release active at the week's first kickoff:

| Week | Games | Served release | Best tier now | Basis |
|---|---|---|---|---|
| 7 | 55 | `d0272a48` | 2 | Local candidate rows reproduce Production's registered digest `c62e6bb8`; reconstruction match recorded in the V5 parity evidence |
| 7 | 4 | none in the chain | 4 | Kickoffs 2026-10-13 23:00 to 10-15 02:09 UTC precede the first retained Production activation; no served release is retained for them |
| 8 | 56 | `12515832` | 2 | Local candidate rows reproduce Production's registered digest `be358f44` |
| 9 | 56 | `923f3c7b` | 4 | Digest authenticated, rows gone; `7a59b8a9` is not digest-equivalent |
| 10 | 62 | `3921681d` | 4 | Digest authenticated, rows gone |
| 11 | 67 | `5d50a63e` | 4 | Digest authenticated, rows gone |
| 12 | 66 | `06917363` | 4 | Digest authenticated, rows gone |
| 13 | 69 | `8b2ab3d1` | 1 | Retained Production rows; digest `fba47e99` recomputed and equal |
| 14 | 9 | `98cfabfd` | 2 | Retained Preview rows; digest `6986240c` recomputed; checks hash `07cfc7c7…` equals both environments' readback; upgradeable to tier 1 (Task 5) |
| 15 | 1 | `49d16064` (probable) | unresolved | Production activation time unknown; Preview rows and digest `e7fa1b88…` exist |

Counts over the 445 games (from the evidence file, SHA-256 `b9f752e138eb005e337856de4e69838325cfc97df636096d37d35d7cb11188a0`, byte-identical on two runs): tier 1, 69 games; tier 2, 120 (55 + 56 + 9); tier 3, 0; metadata only (digest authenticated, rows gone), 251; unresolved, 5 (4 Week 7 games before the first retained activation, ids `401871053`, `401871054`, `401871067`, `401871068`, and the Week 15 game). Tier 1 holds only 69 games because `c660d8c8`, although its Production rows are retained, served no kickoff in Weeks 7–15. Weeks 9–12 are classified tier 4 for gate purposes until Task 6 succeeds.

Residual risk on the Week 8–14 attributions: Production history after activation 15 is not retained, so a rollback between activation 15 and the 2026-12-06 23:30:38 UTC bound cannot be excluded by local evidence. Task 5 closes it.

Weeks 9–12 (251 games) are the large gap. Upgrading them needs tier 3: rebuild the full `season_release_predictions` rows for each serving release and prove the rebuild by recomputing its digest against the authenticated one. This is feasible only if every field in the row (including the market snapshot lines at the release's staging time, `run_id` and `created_at`) can be rebuilt from retained inputs; Task 6 is the bounded test of that and fails closed.

## Tasks

Each task lists its owner files; none may edit the frozen forecasts, the forecast path, `phase_f_inputs.py`, `phase_f_fits.py` or `phase_f_controls.py`. All implementation is delegated to workers; the orchestrator integrates.

### Task 1: prospective protocol clarification (amendment 24, text only until approved)

Register before the declaration, as a clarification of amendment 19's comparator, not a change to any threshold or candidate. Draft text to adopt, subject to owner approval:

- The comparator for each Phase F game is Operational V5 **as served**: the forecast carried by the Production release active at the first kickoff of the game's week.
- Registered cutoffs remain the information boundary for candidate inputs. A release active at a cutoff is not the comparator when it predates that week's forecast release; this is the case for every week from 9 to 15.
- A mid-week activation or rollback is handled by the same rule: the release active at the first kickoff governs. Report, for every week, the release active at each game's own kickoff and the count of games where it differs (currently none where a release exists); any kickoff inside a rollback window is listed by game id.
- Games that kick off before the first retained Production activation (four Week 7 games) have no served release in the chain. They stay in the population; their parity evidence is tier 4 and is disclosed, unless the owner accepts it by name.
- A close-week replay release is never the comparator. Post-kickoff replay output is evidence for the replay defect, not for parity.
- The accidental Week 15 exposure is recorded with its timing: the score line was committed on 2026-12-13, amendments 22 and 23 were registered on 2026-12-20 (16:05 and 18:25 EST), the forecasts were frozen on 2026-12-20 (18:28 EST), the remediation was merged on 2026-12-21 (09:22 EST), and the unintended read followed all of these. No performance quantity was computed. All 445 games, thresholds and candidate definitions are unchanged.

Owner files: `docs/plans/2026-11-12/02-offseason-research-protocol.md` (amendment 24). This changes the protocol hash (`6f964138…`) bound by the declaration; register it before `Task 4` and record the new hash. Acceptance: protocol check passes; no number in the protocol changes.

### Task 2: tiered parity gate v2

Files: new `scripts/research/phase_f_served_parity.py` and `tests/research/test_phase_f_served_parity.py`. It imports `reconstruct_games`, `read_columns`, `compare_week` and `write_canonical` from `phase_f_v5_parity.py` and does not change that module.

- Per week and per release, classify tiers 1–4 by the rules above, using only the registered digests, histories and exports pinned by SHA-256 in the evidence, and `release.projection_check` for recomputation.
- The gate passes only when every week is tier 1–3 or carries an owner-named exception. Equality with the final release is reported as `final_release_equal` and never raises a week above tier 4.
- Output includes, per game, the served release at its own kickoff and the per-week differences from the first-kickoff release.
- Exit codes: 0 all weeks proven; 1 any failure or unresolved week; 2 only owner-named tier 4 exceptions remain.

Tests (synthetic, `tmp_path`): a tampered row changes the recomputed digest and refuses; a registered digest whose canonical checks hash differs from the readback is unauthenticated; a week with only final-release equality is UNRESOLVED; a rollback window and a pre-first-activation game are classified correctly; an owner-named exception passes with exit code 2; columns and files are allowlisted (no points, score, result or grade).

### Task 3: identity-keyed team frame and outcome alignment

Files: new `scripts/research/phase_f_teams_frame.py`, edits to `scripts/research/phase_f_outcomes.py` and the scoring path in `scripts/research/phase_f_machinery.py`, with tests. This is the one task that touches the loader and scorer; it makes no change to forecasts.

- **Frame.** `TEAM_FRAME_COLUMNS = (game_id, week, home_id, away_id, home_team, away_team, neutral_site)`, one row per game, 445 rows. `home_id` and `away_id` are the stable numeric team ids of the **pre-cutoff** schedule pin of each game's week (the registered orientation); `home_team` and `away_team` are the canonical labels used by the forecast inputs. The frame is built from the hash-checked schedule pins named in the inputs manifest, projecting identity columns only, and is cross-checked against `inputs_weekNN.parquet` (`team`, `opponent`, `is_home`); a provider spelling is mapped through an explicit alias table (nine spellings found), never silently.
- **Finals have no team columns.** The `finals` pin carries only `season`, `game_id`, `home_points`, `away_points` and `completed` (schema names inspected, no values). Identity therefore comes from the **final-close schedule pin of the same revision** (same `game_id`): the outcome orientation is that schedule's `home_id` and `away_id`. The season loader reconciles `home_points` and `away_points` against the play-by-play scoring of that same schedule row's `home_team` and `away_team` (`src/cks_picks_cfb/season/inputs.py:144-152`), which is code evidence that the orientations agree; a scoring-time reconciliation is outcome-bearing and so is deferred to scoring.
- **Alignment rule.** For each declared game compare the outcome orientation with the declared orientation: identical ids keep the points as published; the two ids swapped reorient (declared home points = the published away points, and the reverse), and the swap is listed by game id; any other difference in the id pair, or in `neutral_site`, refuses. The loader projects only allowlisted identity and points columns and still selects exactly the declared ids.
- **Margin and total** are computed after alignment, so the sign of a margin always follows the declared home team.

### Task 4: bind the frame into the declaration

Files: `scripts/research/phase_f_machinery.py`, `scripts/research/phase_f_forecasts.py` (`cmd_declare`), tests.

- `build_declaration` records `teams_frame_sha256` (canonical-JSON SHA-256 of the frame, ids as integers) and the frame itself, plus the SHA-256 of each schedule pin used and the alias table.
- `check_declaration` and `score()` re-derive the frame from `forecast_dir` inputs (inputs manifest hash verified, pins re-read) and refuse on any difference, before the marker is written.
- `evaluate` takes team identity only from the declaration; the existing `teams` argument is removed from callers.
- `cmd_declare` gains `--inputs-dir` and `--lab-root`.
- The declaration also records `comparator_clause` (the amendment 24 clause hash) and the per-week served-release table from Task 2, so the comparator is part of what is hash-bound.

### Task 5: Production read-only evidence request (owner-authorised only)

No database read is performed without owner approval. If approved, the read is a `SELECT` of identifiers, activation times and digest columns only, from Production:

- `season_release_history` rows after activation 15 (identifies the Week 15 serving release and its activation time);
- `season_releases.projection_checks` and `season_release_predictions` prediction columns (no outcome, grade or result tables) for `98cfabfd` and `49d16064`, which Production still held as superseded releases at the 2026-12-13 prune, to lift Weeks 14 and 15 to tier 1.

The same request can instead go through Codex to Gemini's archive; the result is recorded in the evidence file.

### Task 6: digest-verified rebuild spike for Weeks 9–12 (bounded)

Goal: lift Weeks 9–12 from tier 4 to tier 3, or conclude they cannot be. For each of `923f3c7b`, `3921681d`, `5d50a63e`, `06917363`: rebuild the full `season_release_predictions` row set from the retained run inputs and the market quotes pinned at the release's staging time, recompute the digest with `projection_check`, and compare with the authenticated digest above.

- Pass: digest equal; record the rebuilt rows' hash and promote the week to tier 3.
- Fail or inputs unavailable: stop; the week stays tier 4, and the contract reports it as an unresolved evidence gap. No partial credit, and no alternative digest is substituted.
- Not in scope: reading Gemini's archive worktree, restoring pruned database rows, or changing any release.

### Task 7: re-run and report

Re-run Task 2 on the real evidence; write the results into this contract; no declaration is built here. The declaration is built only after owner sign-off on the gate result and the exception list.

## Verification (applies to Tasks 1–4)

- `uv run pytest tests/research -q -k "phase_f"`, `make check`, `uv run mkdocs build --strict`, `git diff --check`.
- Synthetic identity tests that must exist and pass:
  - one game with home and away swapped in the finals orientation is reoriented and the margin sign follows the declared home team; the total is unchanged;
  - swapped ids in the declared frame refuse in `check_declaration` before the marker;
  - a changed team name, id or `neutral_site` in the frame refuses with a hash mismatch;
  - an outcome whose team-id pair is neither the declared pair nor its swap refuses;
  - a declared game absent from the final-close schedule refuses;
  - alias spelling differences pass only through the explicit alias table.
- Invariants: ledger entries 13, head `44a22a3d…` (reverified below); forecast parquet files `5f9fc3f6…` and `a14b4e58…`; fit manifests `68867e9c…` and `c52287d1…`; inputs manifest `edda1b11…`; no `ratings-lab/v1/phase-f/` directory; `n1a-local-release-archive` worktree untouched.

## Ledger reverification

All 13 entries of `offseason_2027_v1` were re-read and the chain checked with an independent reimplementation of `ledger._read_chain`: every entry has the expected schema, protocol id and look count, each `previous_entry_sha256` equals the SHA-256 of the previous entry's bytes, and there is no 14th entry. Head: `44a22a3dedb979749553a5012e363bb183c3187ce127cce3a5dcb9abe301e738`. Reproduced by the digest-audit evidence file.

## Remaining evidence gaps

| Gap | Games | What would close it |
|---|---|---|
| Week 9–12 serving rows (digests authenticated, rows pruned) | 251 | Task 6 digest-verified rebuild; otherwise tier 4 stays and needs a named exception |
| Four Week 7 games before the first retained Production activation | 4 | Nothing in the release chain serves them; an exception by name, or the legacy serving record if one exists (identify and request it) |
| Week 15 serving release and activation time | 1 | Task 5 (Production `season_release_history` after activation 15) |
| Production rows for `98cfabfd` (Week 14) and `49d16064` (Week 15) | 9, 1 | Task 5 (lifts to tier 1); tier 2 already holds for Week 14 |
| Finals orientation against the final-close schedule | 445 | Code evidence only; confirmed at scoring, outcome-bearing |

## Exact owner decisions needed

1. **Approve amendment 24** as drafted in Task 1 (comparator clause and exposure record), and approve registering it before the declaration. This changes the protocol hash bound into the declaration.
2. **Approve the evidence hierarchy** as written (tiers 1–3 proven; tier 4 never proven) and the rule that the gate passes only with every week at tier 1–3 or named exceptions.
3. **Week 7:** decide whether the four games before the first retained Production activation are accepted as a named tier 4 exception, or must be resolved from a legacy serving record.
4. **Authorise Task 5:** a read-only Production `SELECT` of history rows and prediction columns for `98cfabfd` and `49d16064`, or route the request through Codex to Gemini's archive.
5. **Authorise Task 6** as a bounded, fail-closed spike for Weeks 9–12, and decide whether a failed spike leaves those 251 games as a named tier 4 exception or blocks the declaration.
6. **Approve the team frame design** in Task 3 (ids from the pre-cutoff schedule pin, outcome orientation from the same-revision final-close schedule, swap reorients and any other mismatch refuses) and the removal of the `teams` argument from `evaluate`.
7. **Conditional equivalence ruling (decision 4):** confirm that the readback-hash chain recorded above (prediction digest covered, Preview rows reproducing the registered digest, canonical checks hash equal to both environments' readback) satisfies the condition for `98cfabfd`.


## Implementation results (2026-12-21)

Branch `connor/v6-provenance-remediation-impl`. Nothing was scored, the declaration was not built, no outcome was read, no frozen artifact changed, nothing was pushed. Invariants held before and after: ledger 13 entries, head `44a22a3d…`; parquet hashes `5f9fc3f6…` and `a14b4e58…`; fit manifests `68867e9c…` and `c52287d1…`; inputs manifest `edda1b11…`; no `ratings-lab/v1/phase-f/`. The `n1a-local-release-archive` worktree was never touched (its `git status` could not be run from the isolated session, so it was not re-checked).

### What was built

- **Amendment 24** registered in the Markdown protocol (between `amendment-24-clause` markers) and mirrored in `protocol.yaml` (`phase_f_comparator`, clause hash `ef9e54c4…`). The declaration now binds `protocol_yaml_sha256`, `protocol_md_sha256` and `comparator_clause_sha256`; `check_declaration` refuses if the yaml block and Markdown clause differ. A test pins the pre-amendment yaml content, so no threshold changed.
- **Gate v2** `phase_f_served_parity.py`: comparator per game, tiers 1 to 3 only, no exception input, exit 0 only at 445 of 445.
- **Teams frame** `phase_f_teams_frame.py` (445 rows, frame hash `d87dc396…`), **identity-keyed outcome alignment** in `phase_f_outcomes.py`, and **declaration binding** in `phase_f_machinery.py` and `phase_f_forecasts.py` (frame, schedule pins, alias table, comparator table; re-derived before the started marker; swapped orientation reoriented, any other difference refused; `evaluate` takes identity from the declaration only).
- **Production readback** `phase_f_production_readback.py` and **rebuild inventory** `phase_f_rebuild_spike.py` (with a reader that raises on any finals pin and a grading spy that fails on outcome rows).
- Lab-root defaults come from `CFB_LAB_ROOT`; a test scans every Phase F file for hardcoded user paths.

### Evidence matrix (gate v2 on real evidence: exit 1, 189 of 445 proven)

| Week | Games | Comparator release | Tier | Status |
|---|---|---|---|---|
| 7 | 55 | `d0272a48` (own-kickoff) | 2 | proven |
| 7 | 4 (`401871053`, `401871054`, `401871067`, `401871068`) | none | `UNCOVERED` | blocks declaration |
| 8 | 56 | first-kickoff release | 2 | proven |
| 9 | 56 | `923f3c7b` | metadata only | not proven |
| 10 | 62 | `3921681d` | metadata only | not proven |
| 11 | 67 | `5d50a63e` | metadata only | not proven |
| 12 | 66 | `06917363` | metadata only | not proven |
| 13 | 69 | `8b2ab3d1` | 1 | proven |
| 14 | 9 | `98cfabfd` | 2 | proven |
| 15 | 1 (`401862844`) | unknown | `UNCOVERED` (history gap) | blocks declaration |

Totals: tier 1, 69; tier 2, 120; metadata only, 251; `UNCOVERED`, 5. Rollback 12 contains 63 kickoffs (listed by game id in the gate evidence); rollback 11 contains none. Row-level parity at 1e-9 was also checked for `12515832` and `d0272a48`.

### Step results that did not resolve

1. **Week 7 legacy evidence.** An identifier-only search of local sources found no served forecast for the four pre-activation games; the only record is the post-hoc replay reconstruction, which does not count. Any legacy Production table read is outside the Task 5 authorization.
2. **Production readback aborted at target verification (by design).** Through the restricted role in a read-only transaction, `season_release_history` returned **0 rows** for `environment = 'production'` in activations 1 to 15, so the retained hashes could not be matched and no further data was queried. Candidate explanations, not yet distinguished: the 2026-12-13 prune removed those history rows, or the role cannot see them. Consequences: the Week 15 serving release and activation time, the rollback check after activation 15, and the `98cfabfd` and `49d16064` Production rows (tier 1 for Week 14) remain unobtained.
3. **Weeks 9 to 12 rebuild: all four releases UNRESOLVED.** Recovered and verified: retained rows, registered digests, revision manifests `w9_v3`, `w10_v1`, `w11_v1`, `w12_v2` (match by hash), model manifest, `code_sha` commits (`84e749ef`, `50a78c6f`, `e613add3`, `5fb66530`), and `as_of` (identity that hashes to the retained run id: Week 9 `2026-10-26T15:09:32Z`, Week 10 `2026-11-01T21:13:07Z`, Week 11 `2026-11-08T18:03:33Z`, Week 12 `2026-11-16T17:07:02Z`; the same search reproduced the known `as_of` of `d0272a48`). Missing: the bytes of 12 pinned inputs per release (13 for Week 12): revision pins `byplay`, `drives`, `finals`, `reconciliation`, `schedule`, `venue_games`, `teams`, `venues`, `market_quotes`, Week 12 `historical_lines`, and model pins `terminal`, `historical_population`, `historical_events`. They exist only in remote R2. No rebuild was attempted. Also open: `inputs.load_inputs` reads finals to build prior-week measurements, so a faithful outcome-blind rebuild needs an explicit prior-weeks-only finals allowance that has not been designed or approved.

### Remaining blockers and owner decisions

Update (session 06): the empty Production history is explained, the Week 7 and Weeks 9 to 12 paths are sized, and the owner decisions are reduced to D1 to D6 in [the Phase F readiness review](v6-phase-f-readiness-review.md).

| Blocker | Games | Decision needed |
|---|---|---|
| Weeks 9 to 12 metadata only | 251 | Authorize read-only R2 reads of the listed pins and rule on a prior-weeks-only finals allowance; otherwise the declaration stays blocked (no tier 4 exception exists) |
| Four Week 7 games before the first activation | 4 | Identify a legacy serving record (a legacy table read is outside Task 5) or the declaration stays blocked |
| Week 15 serving release | 1 | Explain the empty `season_release_history`, then approve a diagnostic read (count and range only) or another route to the history |
| Production rows for `98cfabfd`, `49d16064` | 9, 1 | Same as above (Week 14 is already tier 2) |

Disclosure added this session: two session-log lines printed during planning showed Week 6 scores and a 166-157-6 record, and a further identifier search printed three Week 6 early-game scores. Weeks 0 to 6 are outside the 445-game population and already disclosed as exposed (amendment 22); no Week 7 to 15 result was seen.

### Verification status at the end of the session

- `uv run pytest tests/research` passed in full (674 tests before the final test addition); `ruff check`, `ruff format --check`, `mkdocs build --strict` and `git diff --check` were clean.
- The first full `make check` had 3 failures, all in `tests/test_export_2026_holdout.py`, caused by the new rebuild inventory reading the score reconciliation exceptions file without being classified. The fix (classifying it as a `pin_integrity` reader in `scripts/research/export_2026_holdout.py`) was verified only by rerunning that file (31 passed). **The full `make check` has not been rerun since that fix.**

### Priorities for the next session

1. Rerun the full `make check` after the holdout test fix.
2. Investigate the Production release history discrepancy (0 production rows for activations 1 to 15 through the restricted role). Any new Production read, including a count-and-range diagnostic, needs fresh owner authorization.
3. Coordinate with Codex on recovering the historical R2 inputs for Weeks 9 to 12 (the 12 or 13 pinned inputs per release listed above) and on the prior-weeks-only finals allowance. Codex takes over Gemini's infrastructure work while Gemini's weekly quota resets.
4. Investigate legacy serving evidence for the four unresolved Week 7 games.
5. Resolve the remaining provenance gaps before proceeding with the Phase F declaration.

Preserved unchanged: frozen forecasts, ledger entries (13, head `44a22a3d…`), registered thresholds and the 445-game population.
