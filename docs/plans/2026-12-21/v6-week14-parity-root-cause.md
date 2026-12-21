# V6 Week 14 V5 parity failure: root cause

Status: investigation complete, outcome-blind. Nothing was scored, the declaration was not built, no frozen artifact changed, the parity gate was not waived and nothing was pushed. Branch `connor/v6-week14-parity-investigation`. Evidence: [`evidence/week14-parity-audit-2026-12-21.json`](evidence/week14-parity-audit-2026-12-21.json) (SHA-256 `bd4aa1b90ca031eed7e4b0694101e0b2e80d7646a05e629356a4cc766c6db5d2`, byte-identical on two runs), produced by `scripts/research/phase_f_week14_parity_audit.py`. Context: [pre-declaration remediation](v6-pre-declaration-remediation.md).

## Summary

- **Cause.** Game `401869534` (Indiana vs UCLA, neutral-site conference championship, kickoff 2026-12-06 01:00 UTC) is the only game of 445 whose home and away labels differ between the pre-cutoff schedule (UCLA home, captured 2026-11-29 19:59 UTC) and every later schedule (Indiana home, Week 15 pin captured 2026-12-06 23:16 UTC, final-close pin 2026-12-13 04:28 UTC). Operational V5 has no neutral-site rule and its margin head carries an intercept that acts as a home advantage, so swapping the label moves the UCLA-perspective margin by 8.1976 points. The close-week replay release `49d16064` (activated 2026-12-06 23:30 UTC, after kickoff) rebuilt Week 14 from the later schedule, and every later release inherited that.
- **The reconstruction is correct.** It equals the forecast actually served at kickoff (Production `98cfabfd`, activated 2026-11-29 20:15 UTC, before kickoff) on all 444 Week 7-14 games within 7e-15. The gate compared it with a post-kickoff replay, not with the served forecast.
- **Isolated for orientation, not for provenance.** Orientation differs on exactly one game of 445. But served rows for Weeks 9-12, 15 and four Week 7 games are not retained, so 256 games cannot be checked directly. This is a provenance gap, not evidence of a second discrepancy.
- **One correction to the working hypothesis.** The 0.442 total gap does not come from the offset or from input differences. Offsets and inputs are identical across releases; the total head has unequal home and away coefficients, so the label swap itself moves the total. The offset contributes exactly 0 to both gaps once orientation is normalised.
- **Scientific risks found.** (1) V5's forecast for a neutral-site game depends on an arbitrary home label. (2) The Phase F loader joins outcomes by `game_id` with no home-side check, so this game may be scored with its margin sign flipped. (3) A close-week replay changes the graded prediction of this game in public records.

## Which comparator

Amendment 19 defines the comparator as "Operational V5, the forecast served at each pre-week cutoff". Four times are distinct, and the investigation does not redefine the comparator:

| Time | Meaning | Week 14 value |
|---|---|---|
| Registered cutoff | `pre_week_cutoffs[W]` of the week's revision manifest | 2026-11-29 20:04:31 UTC; release active: `8b2ab3d1`, which has no Week 14 predictions |
| First kickoff | earliest game of the week | 2026-12-05 00:00 UTC (the week's kickoffs run to 2026-12-06 01:00 UTC) |
| Game kickoff | each game's own time | 2026-12-06 01:00 UTC for this game |
| Close-week replay | re-forecast of weeks 0..N from the later revision | `49d16064`, 2026-12-06 23:30 UTC |

Read literally, "served at the cutoff" is unavailable for Week 14 (the release active at the cutoff held no Week 14 forecast) and, by the same test, for Week 9 (the serving release `923f3c7b` activated 2026-10-26 16:08 UTC, after the 15:09 UTC cutoff). The first Week 14 forecast served to the public was `98cfabfd`, active at 20:15 UTC, 11 minutes after the cutoff and before any kickoff, built from the pre-cutoff schedule pin `w14_v1`. The reconstruction equals it. Whether that satisfies amendment 19 is an owner ruling (decision 1).

## Evidence for game 401869534

| Source | Home | Margin (home minus away) | Total | Notes |
|---|---|---|---|---|
| Pre-cutoff schedule pin `7ca5a8ec…` (`w14_v1`) | UCLA (id 26) | | | Indiana id 84 away, `neutral_site` true |
| Reconstruction (inputs manifest `edda1b11…`) | UCLA | -1.86774 | 51.62653 | `v5` per team row |
| Production `98cfabfd`, retained Preview twin CSV | UCLA | -1.86774 | 51.62653 | revision `c51cf84f…` (`w14_v1`) |
| Week 15 schedule pin, final-close pin | Indiana | | | kickoff unchanged; `neutral_site` true |
| `49d16064`, `82cd9df4` (Preview database, read-only) | Indiana | 10.06530 | 52.06862 | revision `389185ca…` (`w15_v1`) |
| `0b05a41b`, `85c47f75`, `86927208` (local parquet) | Indiana | 10.06530 | 52.06862 | `state_ref` `Indiana\|UCLA`, `timing_class` replay, stage 4, w16 revisions `11b93509…`, `8bc9128b…` |

The model manifest hash is `a46fa768…` for every release, so the model did not change. All 72 files read, with SHA-256, are listed in the evidence JSON.

## Mechanism and arithmetic

Prediction is `mean = intercept + sum(coef * (x - center) / scale) + offset` (`live.py:337-341`). The margin offset is `offset_home - offset_away` and the total offset is their sum (`offsets.py:219-222`). V5 has no separate home-advantage constant; the margin intercept in the V5 bundle is 7.43334 and `home_host` and `venue_unknown` carry no coefficient (`live.py:172-173`). Rebuilding both orientations from the retained `features.parquet` and the V5 bundle reproduces them exactly:

| | UCLA home | Indiana home |
|---|---|---|
| Margin (home minus away) | -1.867740 | 10.065300 |
| Total | 51.626528 | 52.068618 |

Normalising to the UCLA perspective: -1.867740 versus -10.065300. The gap is 8.197559 = 2 × 4.098780 (the effective home advantage). Of that, the intercept contributes 14.8667 and the rating terms -6.6691. The margin offset flips sign under the swap (-0.1854 to +0.1854) but is already accounted for in the identity, leaving no residual.

Total: 52.068618 - 51.626528 = 0.442091, entirely from unequal home and away coefficients in the total head (home offence +0.5930, home defence -0.4115, away offence -0.1700, away defence +0.4306). The total offset is 2.096963 in both orientations and contributes 0. Maximum residual of the decomposition: 7.1e-15 (target 1e-9).

## Isolated or systemic

- Schedule identity, pre-cutoff pin versus final-close pin, 445 games: 444 identical, 1 swapped; 0 team-id differences; 0 `neutral_site` differences. The "32 home-team mismatches" are 32 games where the provider spelling differs from the canonical label (9 spellings such as UConn/Connecticut, App State/Appalachian State); they are aliases of one team id, and after canonicalisation 0 differ.
- Kickoff times shifted between the pins for 41 games (40 later, 1 earlier, -1 h to +37 h). V5 does not use kickoff time, so this is not a parity issue.
- Population counts. Weeks 7-14 contain 444 games and Week 15 adds the 445th. Amendment 22's 446 included game `401874049` (Mountain West Championship), which first appears in the Week 15 pin (captured 2026-12-06 23:16 UTC) and was correctly removed by the amendment 23 population correction.

Matched / mismatched / missing / source-only against the reconstruction, tolerance 1e-9:

| Source | Weeks 7-14 | Weeks 7-15 | Note |
|---|---|---|---|
| `98cfabfd` (Preview twin) | 444 / 0 / 0 / 0 | 444 / 0 / 1 / 0 | Week 15 not in that release; max gap 7e-15 |
| `8b2ab3d1` (Preview and Production CSV) | 435 / 0 / 9 / 0 | 435 / 0 / 10 / 0 | Week 14 and 15 not yet forecast |
| `c660d8c8` (Production CSV) | 435 / 0 / 9 / 0 | 435 / 0 / 10 / 0 | same |
| `49d16064`, `82cd9df4` (Preview database) | 443 / 1 / 0 / 1 | 444 / 1 / 0 / 1 | mismatch `401869534` (margin gap 11.933, total gap 0.442); source-only `401874049` |
| `0b05a41b`, `85c47f75`, `86927208` (local) | 443 / 1 / 0 / 1 | 444 / 1 / 0 / 1 | same; all equal `85c47f75` on every game |

## Served-at-kickoff provenance

Production release active at each week's kickoffs, and whether its rows are retained locally:

| Week | Release active at kickoffs | Own rows retained? |
|---|---|---|
| 7 | `d0272a48` at the last kickoff; the first four kickoffs (2026-10-13 to 10-15 02:09 UTC) precede the first retained Production activation | Preview twin only; **gap**, serving release unknown for 4 games |
| 8 | `12515832` | Preview twin parquet, 56 of 56 match |
| 9 | `923f3c7b` (activated after the cutoff) | **Gap** |
| 10 | `3921681d` | **Gap** |
| 11 | `5d50a63e` | **Gap** |
| 12 | `06917363`, with a six-minute rollback to `5d50a63e` on 2026-11-18 | **Gap** |
| 13 | `8b2ab3d1` (`c660d8c8` was active at the cutoff) | Production CSV, 69 of 69 match |
| 14 | `98cfabfd` | Preview twin CSV, 9 of 9 match |
| 15 | Unknown; Production history after activation 15 is not retained | **Gap** |

Consequences. The gate's Week 9 tier A evidence (`7a59b8a9`, caveat naming `ba909ab9`) is not the release served during Week 9 kickoffs. Of 445 games, 189 have retained served rows and differ from the final release on exactly 1; 251 (Weeks 9-12) and 5 (four Week 7 games and the Week 15 game) cannot be checked directly. The Week 10-12 and 15 tier B result therefore proves only that the reconstruction equals the *final* release, which is what the gate showed to be an inadequate reference for Week 14.

**Rows to request from Gemini's archive (through Codex), release IDs:**

- `production-season-2026-923f3c7bb97d007642b4d14c` (Week 9)
- `production-season-2026-3921681d03fcfcb0ebfe96b6` (Week 10)
- `production-season-2026-5d50a63ef62a6751f30d7599` (Weeks 11 and 12)
- `production-season-2026-06917363a8ab1b8b79bcb525` (Week 12)
- the Production release active before the 2026-10-15 02:09 UTC cutover (identifier unknown; request the pre-cutover history rows)
- Production `season_release_history` rows after activation 15 (Week 15 serving release, covering candidates `49d16064` and `82cd9df4`)

The 2026-12-13 prune export did not keep projection rows for deleted releases, so these must come from the archive or be rebuilt from run manifests.

### Preview to Production equivalence

Matching release IDs are not accepted as evidence. For `98cfabfd` the Production and Preview activation readback hashes are equal (`07cfc7c7…`); that hash is the SHA-256 of the canonical `projection_checks`, which carry per-table row counts and digests (`release.py:830-845`, `:887-929`). This is independent of the ID but indirect. Production's prediction rows and model and revision hashes for `98cfabfd` are not retained, so a row-level hash comparison is **not possible**. For `8b2ab3d1` both environments are retained and both the prediction-row SHA-256 (`1a3e88d5…`) and readback hash are equal; `c660d8c8` has equal readback hashes. Equivalence for `98cfabfd` is therefore supported by the readback hash and by Preview's activation 22 at 2026-11-29 20:14:37 UTC followed by Production's at 20:15:50 UTC, and is flagged for owner acceptance rather than treated as proven.

## Can a close-week replay change published forecasts or grading?

- A close-week release rebuilds weeks 0 through the closed week from the new revision's schedule at each week's own pre-week cutoff, with `timing_class` replay (`prepare.py:50-55`, `:115-130`).
- `scripts/pipeline/check_release_parity.py` freezes only weeks `0..N-1` (`:545-556`). `98cfabfd` was active at week 14, so Week 14 was not frozen when `49d16064` (Indiana home) was prepared. That is exactly the transition the cited parity chain never covered.
- Grading settles each release's own re-forecast predictions against that revision's finals (`prepare.py:154-160`, `grading.py:186-191`, `:265-266`; read as code only, no grade table opened). So a replay that flips orientation changes the **graded prediction for that game in the public record**, even though the forecast served before kickoff was different. Whether the grade differs cannot be known without outcomes and was not examined.
- Operationally, close-week replay can alter a same-week forecast. Weeks `0..N-1` are protected by the gate and this audit found no change in them among retained rows; Weeks 9-12 are unretained so that is unverified for them.

## Loader orientation risk (reported, not fixed)

The Phase F loader projects only `season`, `game_id`, `home_points`, `away_points` from the final-close finals pin (`phase_f_outcomes.py:32`, `:71-81`), joins on `(season, game_id)` with no home-side check (`phase_f_machinery.py:316-332`) and takes the realised margin as `home_points - away_points` (`:340-346`) against a forecast margin built from the registered rows, where UCLA is home. If the final-close finals store `home_points` for the final-close home team (Indiana), game `401869534` is scored with its margin sign flipped relative to the registered forecast. The total is unaffected. The grading code treats stored points as home-signed for its own revision (`grading.py:265-266`), which makes this likely, but it is inference: confirming needs a read of the points orientation by an authorised party after the declaration rules are settled. Not checked here.

## Week 15 score exposure (disclosure only)

During planning on 2026-12-21 a `grep` of `docs/status.md` printed line 28, which contains the Week 15 (Army-Navy) final score. The line has been in the repository since commit `1c0e5e2d` (2026-12-13 19:36 EST), so it is public. Position relative to the protocol:

| Event | Time |
|---|---|
| Score line committed to `docs/status.md` | 2026-12-13 19:36 EST |
| Amendment 22 registered (population) | 2026-12-20 16:05 EST |
| Amendment 23 registered (445 games, controls) | 2026-12-20 18:25 EST |
| Forecasts frozen (game and team parquet written; merged) | 2026-12-20 18:28 and 18:30 EST |
| Pre-declaration remediation merged (decision rules bound to code) | 2026-12-21 09:22 EST |
| Accidental read by the orchestrator | 2026-12-21, after all of the above |

The exposure came after forecast freezing and after decision-rule registration, so no forecast, fit, threshold or rule could have been influenced. The score was not sought, no performance quantity was computed, and the population and every registered threshold are unchanged. Afterward the investigation used identifier-only searches of status documents. It is one game of 445. Owner ruling requested (decision 4).

## Scientific implications

1. The comparator should be the forecast served to the public before each week's first kickoff, which the reconstruction equals. It is not the final release.
2. V5's served forecast for a neutral-site game depends on an arbitrary home label (8.2 points here, 0.44 on the total). This is disclosed, not corrected: V5 is the comparator as served.
3. Candidate forecasts (R0, E2, blend) were built from the pre-cutoff schedule, so they use the UCLA-home orientation, matching V5 as served. Scoring must therefore use that orientation, or the identity-keyed alignment below.

## Proposed remediation (not implemented)

1. **Parity gate by served-at-kickoff tier.** Primary reference: the Production release active at each week's first kickoff, with its own retained rows. Secondary: the final release, reported but never sufficient on its own. Record the registered cutoff, first kickoff and active release per week (the audit's `served_provenance` section already does).
2. **Identity-keyed outcome alignment.** Make the loader and `evaluate` join outcomes by team identity (`home_team`, `away_team`, or team ids) and reorient points to the registered forecast's orientation, or refuse on any mismatch.
3. **Bind the team-ID frame into the declaration.**
   - `build_declaration` records the canonical-JSON SHA-256 of a `teams` frame (`game_id`, `home_team`, `away_team`, `neutral_site`) derived from the hash-pinned pregame inputs, plus the frame itself.
   - `check_declaration` and `score()` re-derive it from `forecast_dir` inputs and refuse on mismatch, before the marker is written.
   - `evaluate` takes teams only from the declaration.
   - `cmd_declare` gains `--inputs-dir`.
4. **Synthetic tests for swapped designations** (tmp_path only):
   - swap `home_team` and `away_team` in the outcomes for one game: the aligned margin equals the registered orientation, not the stored sign;
   - swap in the declared frame: `check_declaration` refuses;
   - alter a team name or `neutral_site` in the frame: hash mismatch, refuse before the marker;
   - an outcome row whose team set differs from the declared game: refuse;
   - a game in both orientations scored by margin and total: the margin sign tracks the declared home team, the total is unchanged.
5. **Close-week parity.** Extend `check_release_parity.py` close-week mode to report (not block) any change in week N's own predictions, and in particular any home/away change.

## Owner decisions

1. **Comparator definition.** Accept "the Production release active at the week's first kickoff" as the operational meaning of amendment 19's "served at each pre-week cutoff", given that the release active at the literal cutoff held no forecast for Weeks 9 and 14. This likely needs a protocol note.
2. **Tier evidence.** Accept the final-release tier B evidence for Weeks 10-13 and 15 as insufficient on its own and request the archive rows listed above, or explicitly accept the risk. Week 13 and Week 14 now have retained served rows that match.
3. **Identity-keyed outcome orientation.** Approve the scoring-rule clarification in remediation items 2 and 3 (possibly a protocol note). Without it the game's margin sign may be wrong at scoring.
4. **Week 15 exposure.** Rule on the accidental disclosure (keep the game in the population with disclosure, which preserves the registered 445 games and thresholds; or another action).
5. **Preview to Production equivalence for `98cfabfd`.** Accept the readback-hash evidence or ask for Production's rows from the archive.
6. **Week 14 gate.** With decisions 1 and 5, the gate can be re-keyed and re-run on served rows. The gate is not waived by this report.

## Validation

- `uv run pytest tests/research/test_phase_f_week14_parity_audit.py tests/research/test_phase_f_v5_parity.py -q`: 21 passed.
- Two audit runs byte-identical (`bd4aa1b9…`); decomposition residual 7.1e-15.
- `make web-install` then `make check` passed, including web lint.
- The script's column allowlist excludes every points, score, result, grade, final, winner and postgame column (asserted by a test); no finals, grades, outcomes or results pin was read.
