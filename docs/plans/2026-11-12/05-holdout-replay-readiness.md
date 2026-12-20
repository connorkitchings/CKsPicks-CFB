# 2026 holdout replay readiness

- **Status:** In Progress (Phase 1 Tasks 1 and 3 implemented 2026-11-18; Task 2 and Task 4 pending). Approved (Phase 1: Tasks 1 and 3 approved 2026-11-18 for read-only in-season execution; Task 2 live-controller per-manifest exception pinning deferred to post-2026-12-13 alongside [Stage 1a](../2026-10-28/01-data-architecture-operational-safeguards.md); Task 4 export runs after the 2026-12-13 final close). **[Task 4 amendment of 2026-12-13](#task-4-amendment-full-2026-export-draft-2026-12-13): Draft, needs its own approval; Task 4 does not start before it.**
- **Created:** 2026-11-12
- **Amended:** 2026-11-18 (split in-season read-only Tasks 1 & 3 from post-season live-controller Task 2 to isolate `weekly_automation.py` and `refresh_score_exceptions.py` during Weeks 13–15; see [repository review](../2026-11-18/repo-review-and-offseason-engineering.md))
- **Planner:** Sol
- **Approval source:** Owner approved Phase 1 (Tasks 1 & 3) and the Task 2 post-Dec-13 deferral in chat on 2026-11-18 ("1) A1 - yes, A2 - yes").
- **Implementation log:** `session_logs/2026-11-18/03-holdout-replay-readiness-impl.md` (Tasks 1 and 3; the check now covers 12 manifests, adding `w12_v1` and `w12_v2` at exceptions version `8145ebe8`, the sixth git version of the file)
- **Commit policy:** Commit on local `dev` with implementation. Tooling (Tasks 1 & 3), controller cutover (Task 2, post-2026-12-13) and the export (Task 4, post-2026-12-13) are separate steps.

## Goal and acceptance

The [research protocol](02-offseason-research-protocol.md) scores a frozen offseason candidate on 2026 exactly once, week by week, at the information available then. That needs every 2026 week's pre-kickoff inputs, the outcomes and the captured lines to be reproducible and hash-pinned. This contract makes that true without changing the 2026 record, any release or any model.

Acceptance:

1. **Every 2026 revision manifest can be re-prepared from its own pins.** For each of `w7_v1`, `w8_v1` to `w8_v3`, `w9_v1` to `w9_v3`, `w10_v1`, `w11_v1`, `w11_v2` (and the final close manifest once it exists), the exact score-reconciliation-exceptions file the manifest pins is recoverable and a prepare dry run reaches the pinned inputs without an `input checksum changed` failure.
2. **From the 2027 season on, each manifest pins its own immutable exceptions file**, so no in-place edit can invalidate an earlier revision.
3. **A frozen 2026 holdout export exists after the final close**, with a manifest of hashes: per week the pre-kickoff inputs the V5 run used (the revision manifest and every pinned input), the outcomes, and the captured lines (the early-week lines the record uses; the near-kickoff captures are included separately and labelled analysis only).
4. The export contains no information dated after its week's cutoff in the inputs for that week, and a test shows it.

## Baseline and constraints

- The limitation today ([weekly runbook](../../ops/weekly_runbook.md), step 1d, "Known limitation", owner-accepted 2026-10-25): `conf/season/2026/score_reconciliation_exceptions.json` is edited in place, and each manifest pins its SHA-256, so prepare fails for any manifest but the newest.
- **Verified 2026-11-12 (read-only):** the file's git history holds 5 commits and 5 distinct versions, and every manifest's pinned SHA-256 matches one of them (`w7_v1` at `2807e087`, `w8_*` at `fa1b2b61`, `w9_*` at `d8c5ac35`, `w10_v1` at `c3ee43ee`, `w11_*` at `e613add3`). The inputs are therefore recoverable. What has not been tried is a prepare dry run from a restored version.
- Released weeks are stored and unaffected; rollback reuses stored releases without reading the manifest. Out of scope: changing any 2026 release, the exceptions content, the Production database, or how the 2026 weeks run from here.
- The score-attribution repair under consideration ([contract 04 report](../../modeling/score_attribution_investigation_2026.md)) would change observations for the next model. A holdout export that holds the original inputs lets that repair be applied on top, without altering the frozen inputs.
- Stop gates: if a manifest's other pins (not the exceptions file) also fail to resolve, stop and report which; if a re-prepare needs a provider call, stop and ask.

## Ordered changes

1. **Recovery check (read-only).** For each manifest, restore its pinned exceptions version from git into a scratch path and verify the hash; run `run_season.py prepare` as a dry run in a disposable checkout (as the repo's release-parity tests do) and record the result. Output: a table in the implementation log, one row per manifest.
2. **Per-manifest exceptions pin (2027 and later).** Change the builder and the weekly controller so each new manifest pins a versioned file (for example `conf/season/<year>/score_reconciliation_exceptions_w<N>_v<K>.json`) that is written once and never edited. Acceptance: existing 2026 behavior and tests pass unedited; a new test proves an earlier manifest still prepares after a later week's exceptions change. This touches the weekly controller, so it lands only outside the Sunday and Monday windows and is validated in the 2027 Preview rehearsal before it is used in Production.
3. **Holdout export tool.** A read-only script that, for a given manifest list, copies or references each pinned input with its hash, adds the final outcomes and the captured lines, and writes an export manifest. Acceptance: running it twice yields identical bytes; the export carries no input timestamped after its week's cutoff.
4. **The export (after 2026-12-13).** Run the tool against the final close, store the export in the research bucket (blocked on provisioning `CFB_R2_LAB_*`; otherwise a local copy with its manifest hash recorded in the repository), and record the manifest SHA-256 in this contract and the backlog.

## Validation

- Task 1: each of the 10 current manifests either reproduces its pins or is listed with the reason.
- Task 2: tests for the builder and controller; `make check`; a Preview rehearsal before 2027 Production.
- Task 3: determinism and cutoff tests on a fixture season; `git diff --check`; `uv run mkdocs build --strict`.
- Task 4: re-run the export tool and compare hashes; confirm the near-kickoff captures are listed separately and flagged analysis only.

## Handoff/amendments

Approval and resume gate: on 2026-11-18 the owner approved **Phase 1 (Tasks 1 and 3 only)** for in-season execution. Do not edit `scripts/ops/weekly_automation.py`, `scripts/pipeline/refresh_score_exceptions.py`, or `scripts/pipeline/build_season_revision.py` during Weeks 13–15: **Task 2** is explicitly deferred until after the 2026-12-13 final regular-season close alongside [Data architecture Stage 1a](../2026-10-28/01-data-architecture-operational-safeguards.md). **Task 4** waits for the 2026-12-13 final close and the research bucket.

- **Amendment (2026-11-18):**
  - *Reason:* Keep the live weekly automation on `dev` completely untouched for the final three regular-season closes (Weeks 13–15), since git history already preserves every week's committed `score_reconciliation_exceptions.json` bytes.
  - *Previous approach:* Task 2 could land in any midweek window outside Sunday/Monday runs.
  - *Revised approach:* Split into Phase 1 (Tasks 1 and 3: read-only git-pin recovery verification and standalone read-only holdout export tool, authorized now) and Phase 2 (Task 2 controller/builder per-manifest exception pinning + [Stage 1a](../2026-10-28/01-data-architecture-operational-safeguards.md), deferred until after 2026-12-13).
  - *Impact:* Zero live-pipeline blast radius in-season while preparing the holdout exporter ahead of 2026-12-13.

### 2026-11-19 export preflight

- The current export CLI rejects `w7_v1` before writing output. Of the 12 manifests through `w12_v2`, it is the only manifest whose top-level `captured_at` (October 14, 14:42 UTC) is later than its newest declared pre-week cutoff (October 13, 18:00 UTC). The November 18 pin recovery check proves the inputs can be recovered. This separate check concerns when an input was available. The other 11 manifests passed the exporter's current checks with the Preview reader, including hash and capture-time validation for their pinned market quotes.
- Preview R2 readback of the hash-pinned Week 7 schedule and quotes confirmed that all 610 Week 7 quote rows, covering 59 games, were captured after the cutoff. Four rows were at or after their game's actual kickoff. The exporter guard is still in force.
- Before Task 4, resolve Week 7 explicitly in this contract. Retain the original manifest and hashes as replay provenance. For a forecast-time market view, require each quote to meet its game's applicable cutoff and leave Week 7 market coverage missing unless earlier quotes with proven identity and timestamps are recovered. Verify football-input timing independently. Add a real-manifest regression test before rerunning the final export twice and recording its hash.

Related: [near-kickoff line capture](01-near-kickoff-line-capture.md) (the captures included in the export), the [research protocol](02-offseason-research-protocol.md), and the [2026-11-18 repository review](../2026-11-18/repo-review-and-offseason-engineering.md).

### Week 7 resolution (owner decision 2026-11-24)

- **Scope:** only the Week 7 market quotes are reset. Week 7 stays in the holdout export; its football inputs and outcomes are unchanged and their timing is still verified independently, as required above.
- **Quotes:** replace the 610 late quote rows with the latest earlier quotes that meet each game's cutoff and have proven identity and timestamps. Slightly stale lines are acceptable to the owner ("it worked already so getting slightly out of date lines isn't terrible"). Where no such quote can be recovered, Week 7 market coverage for that game stays missing; no late quote is relabelled or backdated.
- **Provenance:** the original `w7_v1` manifest and its hashes are retained as replay provenance. Whether the exporter's `captured_at` guard needs a new manifest is an implementation question for Task 4, with a real-manifest regression test and two identical export runs, per the paragraph above.
- **Market use:** unchanged. Quotes feed only post-freeze (L2) monitoring, never selection.

## Task 4 amendment: full 2026 export (Draft, 2026-12-13)

**Approval:** pending, separate from the [Increment 4 ridge contract](../2026-12-13/success-rate-ridge-comparison.md), which this work does not gate. This amendment replaces the text of ordered change 4 and adds to acceptance items 3 and 4. Task 2 stays out of scope.

- **Reason:** the final close has passed, and the export as written does not say which pins cover Weeks 0–6, does not verify football-input timing, and would pick up manifests that do not belong to the record.
- **Previous approach:** run the Task 3 tool against the final close and record its manifest SHA-256.
- **Revised approach:** below.
- **Impact:** the exporter and its tests change. No release, model, record or Production state changes.

### Scope of the 2026 exclusion

The roadmap and research contracts exclude 2026 from candidate fitting, scoring and the F3 preflight. The exporter necessarily reads 2026. It reads it only to freeze and hash it, and computes no forecast, metric or comparison.

### Acceptance: Week 0–15 coverage table

One row per forecast week:

| Week | Source revision manifest | Cutoff | Football inputs and hashes | Outcomes | Quote coverage (games lined / total) |
| --- | --- | --- | --- | --- | --- |

The manifest chain starts at `w7_v1`, but Weeks 0–6 must be represented. Task 4 documents which pinned source covers them (the earliest manifest's completed-week cutoffs and inputs), or lists the gap explicitly.

### Manifests

- The V5 record lineage runs through the final-close `revision_manifest_w16_v1.json`.
- First extend the Task 1 pin-recovery table to the newer manifests. The table already covers `w7_v1` to `w12_v2`; add `w13_v1`, `w13_v2`, `w14_v1`, `w15_v1` and `w16_v1`.
- `w16_epa_v1` and `w16_epa_v2` are listed as excluded, with the reason: descriptive EPA only, with identical predictions, ratings and grades. The exporter's current `revision_manifest_w*_v*.json` pattern matches both, so the exclusion must be explicit and tested.

### Week 7

The [owner decision of 2026-11-24](#week-7-resolution-owner-decision-2026-11-24) is unchanged.

- Replace the 610 late quotes with the latest earlier quotes that have proven identity and timestamps and meet each game's cutoff. Otherwise coverage stays missing. Where no eligible quote exists, missing market coverage does not block either completion state below.
- Keep `w7_v1` as provenance.
- Add a real-manifest regression test.

### Football-input timing, every week

The current check (`check_cutoff`, `scripts/research/export_2026_holdout.py:37`) compares the manifest's capture time with its newest declared cutoff, and compares quote capture stamps with the manifest capture time only when a reader is supplied. The command line supplies none. Neither check shows that a football input existed at its week's cutoff.

Task 4 checks each football input's capture or availability time against its week's cutoff. Unverifiable inputs are listed, not passed. Where a later manifest is the only pin for an earlier week, the table shows that week's rows as unverified unless a capture record proves otherwise.

### Storage

- Local: `~/cfb_ratings_lab_v6/output/holdout-2026/`.
- Record the reproducible export-manifest SHA-256 (two runs, identical bytes) in this contract and in the [offseason backlog](../../planning/offseason-2027-backlog.md).
- Durable lab storage (`CFB_R2_LAB_*`) stays open on the [roadmap](../../planning/v6-roadmap.md).

### Two completion states

| State | Requires | What it establishes |
| --- | --- | --- |
| **Inventory complete, reproducible** | The Week 0–15 table is filled and two runs produce identical hashes | Reproducibility only |
| **Confirmation-eligible** | Every week's football inputs carry timing proof that they were available at the forecast cutoff | The export can support the one-time holdout score |

If the inventory is complete but timing proof is missing, record **"inventory complete, confirmation blocked"** and name the affected weeks and inputs.

Near-kickoff captures are listed separately as analysis only.

### Files, validation and stop gates

- **Write set:** `scripts/research/export_2026_holdout.py`, `tests/test_export_2026_holdout.py`, this contract, the backlog and the session log.
- **Validation:** tests for the manifest exclusion, the Week 7 real-manifest case, per-input timing (pass, fail and unverifiable) and identical bytes across two runs; `make check`; `git diff --check`; `uv run mkdocs build --strict`.
- **Access:** read-only Preview lake and repository history.
- **Stop gates:** a manifest pin that does not resolve (report which); any step that needs a provider call (ask first).

### Task 4 results (2026-12-20): inventory complete, reproducible; confirmation blocked

Executed under the [V6 completion contract](../2026-12-20/v6-completion-contract.md#task-4-2026-holdout-inventory). Inventory only: no candidate was evaluated, no forecast or residual was produced, finals were referenced by pinned hash and never read, and the schedule and quote tables were read for identity and capture-stamp columns only. Pins were read from the Preview lake (hash-verified) and repository history; no provider was called.

- **Lineage:** 17 manifests, `w7_v1` through `w16_v1`. `w16_epa_v1` and `w16_epa_v2` are excluded explicitly and listed with the reason; a regression test covers the exclusion and rejects unrecognized or post-close names. Every pinned input resolved and matched its hash.
- **Reproducibility:** two runs wrote identical hashes (`~/cfb_ratings_lab_v6/output/holdout-2026/`, second run in `rerun/` with `reproducibility.json`). Export manifest `b5eee0b255c8ca221be0adb45a9f2d3077f9680643a4e92cf72e861ffebe98dd`; inventory `e353041d1b06a151de7cf50d060441626475f33aaaf2815055713c5ac12ae50c`; readable table `8a7f56704e81e5436484847473bc915526bf1585f9a769eea162565ea2b60a8e`.
- **Weeks 0–6 provenance (gap):** no manifest was captured by those cutoffs. The earliest pin is `w7_v1` (captured 2026-10-14), whose football objects are stamped 2026-10-11 or later, after every Week 0–6 cutoff. Those weeks are marked retrospective and unverified.
- **Week 7:** football inputs `observations`, `scoring_events`, `venues` and the exceptions file, and the manifest itself, are stamped after the 2026-10-13 18:00 UTC cutoff. The exporter's capture guard is now a recorded finding, not a rejection. Market coverage for Week 7 is 0 of 59 games (all quote rows were captured late and none is relabelled); the owner rule is unchanged and market coverage never blocks.
- **Week 14:** only `score_reconciliation_exceptions` fails: its pinned version was committed 61 seconds after the cutoff (commit time is author-asserted). Weeks 8–13 and 15 verify.
- **Verdict:** inventory complete, reproducible; **confirmation blocked** for Weeks 0–7 and Week 14, with the inputs named in `inventory.md`. Remediation options (recover availability evidence; rebuild from pre-cutoff captures under its own contract; the owner's D7 amendment path) are listed there. D7 is not decided here.
- **Exposure audit:** the only component shared between the finalists and the exposed candidates (baseline, B1s, B3, P1–P4) is the V5 forecast (documentary registry, not a coefficient comparison); the comparator's public record is disclosed.
- **Caveat:** the pinned schedule holds FBS-vs-FBS games only.
