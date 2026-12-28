# V6 Phase F offline implementation and synthetic rehearsal (Decision D)

**Status:** Approved 2026-12-27 (Decision D, the wording in section 10, decisions 1 to 4 as recommended). Implemented offline on synthetic data (2026-12-27); reviewed and merged into local `dev`, not pushed. Validation reconciled in [section 11](#11-closeout-2026-12-27); the owner accepted the closeout on 2026-12-27, with the documented limitations. No declaration, outcome retrieval or remote operation has happened, and Decisions E and F are not authorized. Open risk: the one-time guard lives in the laboratory directory, so a copied or restored laboratory can be scored again (section 8).

## Context

Amendment 25 is registered (local `dev`, `1e77bdb2`, clause SHA-256 `5a5ae9e8e8e080eb10692251de3cbaa5796df9627c4d6e0c6f5312a8b7bfdb63`). The Phase F code still implements amendment 24: it binds the old clause, requires the served-parity gate, has no score command, no real outcome reader and no descriptive readouts. Decision D builds that machinery and proves it on synthetic data only.

Decision D is given by the wording in section 10. Decisions E and F are not authorized by this contract.

## 1. Recommendation

Extend the existing Phase F modules. Keep the statistics as they are: the decision rules in `evaluate()` (`scripts/research/phase_f_machinery.py:325`) already match the registered clause. The work is in the binding, the declaration, data access and the one-time lifecycle. No new infrastructure or storage.

Inspection found these defects that must be fixed before any declaration:

| Finding | Where | Why it matters |
|---|---|---|
| The started marker is not exclusive. `create_once` silently accepts identical bytes, and two concurrent runs build identical marker bytes | `artifacts.py:81`, `phase_f_machinery.py:1092` | Both pass the marker. Only the ledger race would stop one |
| The whole finals object is downloaded before anything is recorded, then downloaded again | `phase_f_machinery.py:1077`, `:1110` | Amendment 25 requires each retrieval to be recorded; the second read is redundant |
| Declaration checking re-reads all nine weekly schedule pins at scoring time | `phase_f_machinery.py:893` | The pins carry earlier weeks' scores, including population games, so each read is an outcome retrieval |
| The identity reader defaults to `.env` and Preview R2 | `phase_f_teams_frame.py:62` | Caused the December 26 departure |
| Importing the scoring code runs `load_dotenv()` | `ratings_lab/__init__` → `forecast_parent` → `cks_picks_cfb/data/base.py` | Credentials load silently unless the process is scoped |
| Only two code files are hashed (machinery, loader) | `_declared`, `:918` | Importing it loads 112 repository files; a change to the bootstrap or Holm code would go unnoticed |
| The served-parity table and tier gate are declaration requirements | `:834`, `phase_f_forecasts.py:282` | Amendment 24 rules, not governing amendment 25 |

**Numeric warnings (investigated).** The overflow, divide-by-zero and invalid-value warnings are spurious floating-point flags from Apple's Accelerate library in matrix multiplication. On synthetic arrays here: results match exact rational arithmetic to 4.4e-16, stay bitwise identical over 200 repeats, and the flags appear from 445 rows but not 10. They arise in the stack forecast (`e2_layer.py:219`) and the rehearsal's fixture generator (`phase_f_rehearsal.py:92`). Scoring reads frozen forecast files and does not recompute them, and the existing tests show no warning from `evaluate()`. Conclusion: no effect on outputs or decision boundaries on this machine. Nothing is suppressed. A test compares the layer adjustment against a non-BLAS computation.

## 2. Current versus required

| Capability | Now | Required | Action |
|---|---|---|---|
| Forecast construction, frozen fits | Complete | Unchanged | Keep; pin synthetic output bytes before any edit |
| Point rules, Holm, control, labels, adoption | Complete | Same rules | Keep; add boundary tests |
| Probability rules for B | Complete | Same rules | Keep; add boundary tests |
| Outcome alignment by team id | Complete | Same | Keep |
| Clause binding | Amendment 24 | Amendment 25 | Extend; keep the 24 function and tests |
| Comparator | Served release and tier table | Frozen V5 column | Remove from this declaration only |
| Registered input hashes | Forecast and inputs manifests | All six in the clause | Extend |
| Lineage audit, timing evidence | Absent | In the declaration | Add |
| Code and dependency binding | Two files | Full scoring closure | Add |
| Outcome reader | Refuses always | Explicit, scoped lake reader | Add |
| Retrieval records | Absent | Before every restricted read | Add |
| One-time lifecycle | Marker and ledger | Exclusive claim, stage records, value-free failures | Rework |
| Score command | Absent | Present | Add |
| Sensitivity tables (amendment 20 readouts) | Absent | Five tables with receipt and register | Add |
| Rehearsal | 540 synthetic games, 60 per week, no neutral games | 445 across the registered weeks | Rebuild fixtures |

Unchanged: `phase_f_served_parity.py` and the other amendment 24 audit tools, `phase_f_fits.py`, `phase_f_controls.py` (its 446 count is deliberate), `phase_f_inputs.py`, `src/**`, the protocol and `protocol.yaml`, and every frozen file.

## 3. Architecture and execution lifecycle

```
phase_f_cli.py        credential-scope check, then imports; declare | score | readout | verify
  phase_f_binding.py    code closure, dependency versions, numeric self-check
  phase_f_machinery.py  forecast (unchanged), evaluate, declaration
  phase_f_execution.py  lock, journal, retrieval records, one-time lifecycle
  phase_f_outcomes.py   pure decode and align functions on verified bytes
  phase_f_readouts.py   five descriptive tables from the stored result bundle
```

### 3.1 Binding

`comparator_clause_text` takes the markers as arguments (defaults stay amendment 24, so existing tests are unchanged). A new `equal_information_binding` checks the amendment 25 clause against `phase_f_equal_information.clause_sha256`, the constant `5a5ae9e8…bfdb63` and the file hashes. The declaration also records the amendment 24 clause hash, unchanged. `decision_rules` states the comparator, population, recovery and readout rules and names the clause as governing.

### 3.2 Declaration (schema 2)

Registered values live in one `Registration` record. The command line always uses the real one; only tests can inject a synthetic one.

| Bound item | How |
|---|---|
| Protocol Markdown, YAML, amendment 25 and 24 clause hashes | Re-hashed |
| Game and team forecast files, forecast manifest | SHA-256 of the file bytes, equal to the registered values (no re-serialisation) |
| Candidate and control fit manifests, inputs manifest | Equal to the registered values |
| Timing evidence (`2d0ec58a…`) | File hash; weeks 7 to 15 verified with no unproven input |
| Served-equality evidence (`0d753a82…`, `bd4aa1b9…`) | File hashes; used only by the first readout |
| Population | Sorted game-id hash, 445, per-week counts, excluded game |
| Team identity | Team frame (ids, names, neutral flag, orientation), its hash, alias table, nine pin URIs and hashes |
| Outcome source | Final-close revision manifest name and file hash; finals and schedule URIs and hashes taken from it, never typed |
| Lineage audit (amendment 19) | The shared-component table from the feasibility audit, with fit-manifest training seasons and module hashes checked |
| Ledger position | 13 looks and the hash of look 13 |
| Code | Path and SHA-256 of every repository file loaded by importing the command module in a fresh interpreter |
| Dependencies | Python version, CPU architecture, installed versions of every distribution that closure loads |
| Numeric self-check | Hash of `evaluate()` on a fixed synthetic case, rounded to 12 significant digits |
| Rules | Spec, thresholds, decision-rule text, readout definitions |

**Drift refuses before any retrieval.** `score` re-derives every field and compares. It also requires: the declaration file is tracked and identical to `HEAD`, the tree is clean, and every repository module loaded in the running process is in the declared list. Unrelated repository changes are not bound. A change to any bound file or package refuses, and needs a new, separately authorized declaration.

**Why this binding approach.** Binding the commit or whole directories would refuse on unrelated work. A hand-kept file list is what exists now and is incomplete. The import closure is exact, and a rehearsal test proves a full synthetic score loads nothing outside it.

### 3.3 Data access

- `build_teams_frame` requires a reader; `_default_reader` is deleted.
- `LakeReader` requires `CKS_CREDENTIAL_SCOPE=lake-read` (existing read-only scope), the three `CFB_R2_LAKE_READ_*` values and a bucket variable named on the command line. It reuses `R2LabStore` (`artifacts.py:92`) for reads only. No default reader exists anywhere.
- The command module checks the scope before importing project code, using `enforce_credential_scope`, and refuses an unscoped process. The scope sets `PYTHON_DOTENV_DISABLED=1`, so the import-time `load_dotenv()` does nothing.
- Declaration (Decision E) reads the nine weekly pins, needs its own exact authorization text and records each read. It cannot read finals.
- Scoring (Decision F) reads exactly two objects, finals and final-close schedule, once each. **It does not re-read the weekly pins** (decision 1 in section 8). It checks the committed team frame against its hash, against the hash-pinned input files (names and home/away rows), for one-to-one name and id mapping, and against the final-close schedule.

### 3.4 Terms kept distinct

| Term | Record |
|---|---|
| Retrieval authorization | The exact text on the command line; never stored as a standing permission |
| Outcome retrieval | Numbered intent record written **before** the read |
| Retrieval receipt | Size, observed SHA-256, status; written after the read |
| Execution attempt | Started marker, claimed exclusively, before any score is decoded |
| Statistical look | Ledger entry 14 |
| Computed result | In memory once a forecast is compared with an outcome |
| Persisted receipt | Result files, then the scoring receipt |

The marker holds a unique nonce so a second writer always conflicts. A process file lock (released automatically if the process dies) stops concurrent runs before retrieval.

### 3.5 States

Order: lock → authority and scope → preflight (declaration, code, dependencies, self-check, ledger, markers, storage writable) → intent → read → hash, schema, key coverage and identity alignment → **claim marker** → ledger append → decode points → record "comparison starting" → evaluate → persist decisions, scored outcomes → persist sensitivity → receipt.

| Case | What exists afterwards | Retrieval recorded | Evaluation | Next step |
|---|---|---|---|---|
| Success | Everything | Yes | Consumed, result final | Readouts |
| Refusal before retrieval | Nothing | No | Not spent | Fix; owner directs a new run |
| Read error or hash mismatch | Intent, failure receipt | Yes | Not spent | Same |
| Schema, identity or coverage failure | Retrieval records | Yes | Not spent | Same |
| Failure before the marker | Retrieval records | Yes | Not spent | Same |
| After marker, before ledger append | Marker | Yes | Consumed unless recovery is approved | Owner; no ledger entry added later |
| After ledger append, before comparison | Marker, look 14 | Yes | Consumed unless recovery is approved | Owner; recovery would be look 15 |
| During computation | Plus "comparison starting" | Yes | **Consumed** | None |
| Computed, not persisted | Same | Yes | **Consumed; result lost** | None |
| Decisions persisted, later step fails | Decisions | Yes | Consumed | Report from stored bytes; no re-evaluation |
| Failure after persistence | Result files | Yes | Consumed | Same |
| Second invocation | Unchanged | No | Unchanged | Refuses on the marker |
| Concurrent invocation | Unchanged | No | Unchanged | Refuses on the lock, then the marker claim |

No retry and no recovery code is built. The existing early refusal on any marker stays.

**Diagnostics without values.** Each stage writes a create-once record. From the first restricted read onward, a failure records only stage, exception type and source file and line, never the message or a traceback with values. Warnings are recorded by category and location. The command prints stage names and hashes; it never prints a score or result. The absence of the "comparison starting" record, plus those records and the storage listing, is the evidence rule 4 asks for. It supports an owner judgement; it does not decide one.

**Decisions before reports.** Gates, hypotheses, probability results, label and eligibility are persisted before SPA, MCS and the clustered intervals run, so a failure in a non-deciding statistic cannot lose the result.

### 3.6 Readouts

`readout` consumes only the stored result bundle (no retrieval, no ledger look). It verifies each file against the receipt, reproduces the registered MAEs, gains and intervals exactly before any subset, then writes five tables:

| Table | Games | Interval |
|---|---|---|
| V5 verified as served: gate-v2 passing Week 7 and 8 games (111), all Week 13 (69) and Week 14 (9) | 189, in 4 blocks | 95% block, block count shown |
| Without `401871053`, `401871054`, `401871067`, `401871068` | 441 | 95% block |
| Without neutral-site games | 436 | 95% block |
| Neutral-site only | 9 | None; MAEs and gain to one decimal |
| Each week | 59, 56, 56, 62, 67, 66, 69, 9, 1 | None |

Each row covers stack, blend and control on margin and total: games, blocks, both MAEs, mean gain. Output has a receipt (inputs, commit, output hashes, command), a readout-register entry in the format of `historical_scorecard.py:1132`, a "produced after the registered look" statement, and a second run that must reproduce the bytes.

## 4. Rule-to-test traceability

Boundary cases use exactly representable values or a margin of 1e-6.

| Registered rule | Implementation | Behavioural tests |
|---|---|---|
| Frozen V5 column is the comparator, no served gate | declaration | Builds with no gate file; refuses a forecast file that differs by one byte |
| 445 games, per-week counts, `401874049` excluded | `evaluate`, declaration | 444, 446, wrong week, non-FBS row, excluded game present in finals is ignored |
| Gain, 95% paired season-week bootstrap, 2,000, seed 20260928 | `_gain`, `block_bootstrap` | Independent recomputation equals; same bytes across two processes |
| Holm family of four | `_holm_pass` | Hand-computed step-down; control keys never enter it |
| Pass: adjusted p ≤ 0.05 and lower bound > 0 | `_holm_pass` | p at and just above 0.05; lower bound 0 and just above |
| 0.10 candidate-level non-regression | gates | 0.099999 passes, 0.100001 fails both targets, for candidates and control |
| Stack beats blend on team-score MAE | `_team_score_gain` | Stack better on team score but equal on margin; lower bound 0 |
| Label precedence | `classify` | All 16 pass combinations times both stack-beats-blend values |
| B: two-hypothesis family, both required | `_probability` | One passes, other fails; family size two |
| Floors 0.0025 and 0.025 | `_probability` | Just below and above each |
| Slope 0.85 to 1.15, coverage 0.87 to 0.93 | `_probability` | Both edges of each; slope fit cross-checked against an independent solver |
| Blend mean non-regression, 1e-9 and 0.10 | `_mae_non_regression` | Existing cases plus both edges |
| B informational if `confirmed_stack` | `_probability` | Each label |
| Control substitution, clears on either target, blocks blend | gates, `adoption_eligibility` | Each target alone; control failing the other target's 0.10 gate |
| Only a confirmed blend with a clear control is eligible; V5 operational | `adoption_eligibility` | Every label |
| Alignment, neutral orientation | `align_outcomes` | Swapped, third team, neutral mismatch, name/id swap in the frame |
| Deciding nothing: intervals, SPA, MCS | `_sensitivity` | Garbage or raising SPA/MCS changes no decision and loses nothing |
| Amendment 20 conditions | readouts | Refuses on a changed input or a non-reproducing anchor; no ledger write; byte-identical rerun |
| Rules 1 to 3, 7, 9 (one result) | execution | Fault injection at every row of section 3.5; duplicate and two-process concurrency |
| Rules 4 to 6, 8 (recovery) | not implemented | No flag, function or path removes or bypasses a marker |

## 5. File-by-file plan

| File | Change |
|---|---|
| `scripts/research/phase_f_machinery.py` | Marker arguments; amendment 25 binding and rules; `Registration`; declaration schema 2; `evaluate` split into decisions and reports with identical numbers; refuse a scored count other than 445; remove `score`, `PhaseFEnvironment` and the served table from this path (`comparator_release_table` stays, tested directly) |
| `scripts/research/phase_f_binding.py` (new) | Closure, dependency versions, self-check |
| `scripts/research/phase_f_execution.py` (new) | Lock, journal, `LakeReader`, retrieval records, lifecycle, `verify_receipt` |
| `scripts/research/phase_f_cli.py` (new) | Scope check; `declare`, `score`, `readout`, `verify`. `score` takes the declaration path, lab root, forecast and inputs directories, bucket variable and authorization text; nothing scientific |
| `scripts/research/phase_f_outcomes.py` | Functions take verified bytes; footer schema type check before the marker (no statistics or values read) |
| `scripts/research/phase_f_teams_frame.py` | Reader required; delete `_default_reader`; add frame-consistency check |
| `scripts/research/phase_f_readouts.py` (new) | Section 3.6 |
| `scripts/research/phase_f_forecasts.py` | Remove `declare` and `--served-gate`; `forecast` unchanged |
| `scripts/research/phase_f_rehearsal.py` | Section 6 |
| `tests/research/test_phase_f_{machinery,identity_binding,outcomes,outcomes_alignment,teams_frame}.py` | Retarget to the new interfaces; move gate assertions to the helper |
| `tests/research/test_phase_f_{amendment25,binding,execution,readouts,rehearsal}.py` (new) | Sections 4 and 6 |
| Docs: roadmap, plan index, methodology contract, contract file, session log, `scripts/research/README.md` | State only |

`tests/research/test_phase_f_comparator_binding.py` changes only if an assertion depends on a moved name; its amendment 24 and 25 assertions stay.

## 6. Synthetic rehearsal

- **Population:** the real 445 public game ids and weeks from the committed, outcome-free gate evidence, so the 189 and 441 subset rules run against their real definitions. Everything else is invented: teams with one-to-one ids, forecasts, probabilities, sigma, scores.
- **Cases:** 9 neutral games (weeks 9: 2, 10: 1, 14: 5, 15: 1), swapped orientation, alias spellings, the excluded game and unrelated games in finals and schedule, synthetic fits and control.
- **Scenarios with known answers:** one per label, control clears and does not, B pass and fail.
- **Isolation:** temporary lab, ledger seeded with 13 looks, temporary git repository for the committed-declaration checks, mocked lake client. A guard fails the test on any socket connection or credential-shaped variable. It asserts the real frozen files, `conf/` and the protocol are byte-unchanged.
- **Acceptance:** declare and verify succeed; every bound item tampered in turn refuses with no retrieval; score yields the planted label; two independent runs give identical result and readout bytes (timestamps and nonces live only in journal records); every state in section 3.5 matches by fault injection, including a killed subprocess; the ledger has exactly 14 looks; no score or result appears in captured output; modules loaded during scoring are within the declared closure.

## 7. Milestones

| | Scope | Acceptance | Commit | Independent review |
|---|---|---|---|---|
| M1 | Amendment 25 binding, rules, evaluate split, boundary and warning tests | Numbers identical to before on synthetic input; section 4 statistics rows pass | 1 | **Statistics** |
| M2 | Declaration, binding module, explicit readers, teams frame | Tamper matrix refuses; no default reader; no `.env` load | 1 | **Declaration integrity** and **data access** |
| M3 | Execution lifecycle and command | Every state and concurrency test passes | 1 | **Attempt lifecycle** |
| M4 | Readouts | Five tables, anchors, receipt, register, repeat | 1 | With statistics |
| M5 | 445 rehearsal, docs, full gate | Section 6 and section 9 | 1 | Whole-change review before merge |

M1 can be reviewed alone. M2 and M3 are reviewed separately but merge together, because the command depends on the new declaration. Each commit passes its focused tests. Work happens in one worktree; review findings are fixed before the merge into local `dev`.

## 8. Risks and decisions

**Decisions for you** (recommendation first):

1. **No weekly-pin read at scoring.** Rely on the committed, hash-bound team frame and the checks in 3.3. The alternative re-reads nine outcome-bearing objects during scoring. The feasibility audit expected the re-read, so this is a change of expectation.
2. **Authorization text for the declaration's pin read:** `Authorized: read Phase F schedule pins.` The scoring text is already registered.
3. **Strict dependency binding.** Any bound package upgrade forces a new declaration. Cheap before scoring, and recommended.
4. **After a refusal that followed a retrieval**, require a fresh instruction from you before another run. The amendment spends nothing, so this is procedure, not code.

**Material risks:**

- A declared game with a null or missing score inside an otherwise valid finals object is found only after the marker, and spends the evaluation. Checking earlier would mean decoding scores, which the clause forbids.
- Recovery is possible only before the first comparison. A later crash loses the 2026 evaluation.
- The one-time guard lives in the lab directory. A deliberately copied lab could be run again; binding look 13 does not prevent that.
- D cannot verify the real finals schema, retrievability, lake credentials, bucket choice or the real lab. These surface in E or F, in the pre-marker stages except as above.
- The final-close manifest is expected to be `revision_manifest_w16_v1.json`; E confirms it (later `w16_epa` manifests also exist).
- The recalibration slope comes from a numerical optimiser with no convergence check. D cross-checks it and does not change the shared function.
- Bit-level reproducibility is shown on this machine only.

## 9. Validation

All credential-free, from the worktree:

```zsh
RUN=(uv run python scripts/ops/run_scoped.py --scope offline --)
LOG=$(mktemp -d)
$RUN uv run pytest tests/research -k phase_f -q
$RUN uv run ruff check scripts/research tests/research
$RUN uv run ruff format --check scripts/research tests/research
$RUN uv run mkdocs build --strict --site-dir "$LOG/site" > "$LOG/mkdocs.log" 2>&1
git diff --check
git diff --stat -- docs/plans/2026-11-12 conf src    # must be empty
```

Completion gate, on local `dev` after the merge: `$RUN make check > "$LOG/check.log" 2>&1`.

- MkDocs and the full suite read restricted pages. Output goes to files; only exit codes, failing test ids and warning paths are shown. The rendered site is never opened and `$LOG` is deleted.
- If `make check` needs web dependencies that are absent, I report that rather than install them.
- Validation cannot exercise real storage, real outcomes or the real lab (section 8).

## 10. Proposed Decision D approval

> Approved: Decision D only. Implement the amendment 25 Phase F machinery as described in this contract, tested on synthetic data, with decisions 1 to 4 as recommended. Work offline and without credentials in a worktree, change only the files in section 5, commit locally, merge into local `dev` after the independent reviews, and do not push. The protocol, `protocol.yaml`, `src/`, frozen forecasts, fits, inputs, the real laboratory and the real ledger are not changed or read. Decision E (declaration, schedule-pin read), Decision F (scoring, outcome retrieval), any remote operation, laboratory backup, push, publication and promotion are not authorized.

## 11. Closeout (2026-12-27)

### Owner decision on the laboratory limitation

No laboratory path check is added. The single-laboratory limitation in section 8 is accepted: binding a filesystem path gives incomplete protection against restoration and restricts portability. Locking, attempt markers, ledger verification, retrieval receipts and recovery rules are unchanged. **The authoritative laboratory must be used for the eventual evaluation. Copies and restored backups must never be scored.**

### Validation

`make check` passed as one command (exit 0) at `f09cc792`, in a fresh local clone with no `.env` file, an emptied environment, an empty home folder, outside network access blocked and `CFBD_API_KEY=ci-placeholder`, the value CI uses. Locked dependencies came from the local cache; `web/node_modules` was copied from the main checkout (same lockfile).

| `make check` step | Result |
| --- | --- |
| Ruff format and lint | Passed |
| Contracts and quality registry | Passed |
| `pytest tests -n 4` | 6,886 passed, 53 skipped, 0 failed |
| `mkdocs build --strict` | Passed |
| Web lint, typecheck | Passed |
| Publication tests | 586 passed, 0 failed |
| Ordinary `next build` (no fixture mode) | Passed |
| `ops/noon-dispatch` tests | 14 passed |

The 53 skips: 31 Phase E rehearsal tests and 1 historical scorecard test need a ratings laboratory; 11 need a PostgreSQL URL; 4 need cfbfastR reference files; 6 need other local inputs or are skipped by design.

The Phase F tests also pass with warnings as errors (483 passed), ignoring only the matrix-multiplication warning. CI itself has not run: it uses Linux, runs the whole suite with warnings as errors and runs the database suites against PostgreSQL.

The 16 failures in the earlier gate on the main checkout came only from the offline scope removing `CFBD_API_KEY`.

### Departure: the earlier gate read the real laboratory

Section 10 says the real laboratory is not read. The first `make check` on the main checkout (offline scope, real home folder) ran 32 tests that open `~/cfb_ratings_lab_v6` when it exists: the Phase E rehearsal tests (they copy stage outputs to a temporary folder) and the historical scorecard reproduction test (2,998 historical games). That run skipped 32 fewer tests than the isolated run, which accounts for them. The tests are written to read only, and the run passed them. The laboratory was not inspected afterwards. No 2026 outcome is known to have been read: these tests are built on historical inputs.

### Numerical warnings

They are spurious floating-point flags from Apple's Accelerate library in matrix multiplication (section 1). Capturing warnings around `decide` and `report` on two synthetic 445-game cases showed none, so they do not reach the registered decisions.

### Review findings and remaining risks

Every confirmed defect from the independent reviews is fixed. The last fix commit, `92ec1cea` (the `verify` hash check, the full team alias map and a registered-values test), had no independent review. Accepted as they stand:

- A copied or restored laboratory can be scored again (owner decision above).
- A removed lock file lets a second process start; the exclusive marker still allows one evaluation.
- Writes are not atomic or flushed to disk; a power loss or full disk could leave a partial file.
- `readout` needs the scoring receipt, and `verify` cannot check a run without one. A readout rerun at a later commit is not compared with the first.
- The look-13 hash and the lineage audit table are taken as found at declaration. Team ids and neutral flags in the frame rest on the committed file and the schedule alignment.
- Three declaration checks have no test of their own: the forecast-manifest file list, the forecast-to-inputs link and a declaration file outside the repository.
- The section 8 risks about finals content, recovery, real storage and reproducibility on one machine still apply.

### Addendum: test isolation from the real laboratory

This corrects the two subsections above; their text is left as written. **Neither validation run was isolated from the laboratory.** The "fresh local clone" run had an empty home folder, but one test file named the laboratory by absolute path, which an empty home does not affect. The same setup also did **not** block outside network access: its own network probe printed `NETWORK OPEN`, because a rule allowing local addresses let outbound connections through. It had no `.env` file and an emptied environment, so it held no credentials.

| Access to the real laboratory | Gate at the time | Status |
| --- | --- | --- |
| `test_phase_e_rehearsal.py` hashes every file in the real ledger directory | Home default | Confirmed, main-checkout gate |
| Other Phase E rehearsal tests and the historical scorecard test | Home default | Confirmed, main-checkout gate |
| `test_e2_look13.py`: two tests read a synthetic feasibility summary by hardcoded path | File present | Confirmed, main-checkout gate and isolated-clone runs (from skip counts) |
| The same file's module-level `glob` | Any collection of `tests/research` | Path probed, including focused Phase F runs |
| The second main-checkout run, which stopped at worker start-up | Unknown | Possible |

No 2026 outcome is known to have been read. No write is known; these tests are written to read only. The laboratory was not inspected.

**Fix.** A test reaches a real laboratory only when both `CKS_REAL_LAB_TESTS=1` and `CFB_LAB_LOCAL_ROOT` are set (`tests/real_lab.py`); there is no default or hardcoded path. `tests/test_real_lab_isolation.py` checks this against a fake laboratory with no permissions. `src/`, `conf/`, the research scripts and Amendment 25 are unchanged. Manual research scripts that default to the home laboratory when run by hand are not covered.

While the fix was being written, two runs of the new regression test against the old code tried to stat the hardcoded path. The test sandbox refused it.

**Validation of the fix.** On local `dev` at `aaa39bb2`, in a fresh local clone with no `.env`, an emptied environment, an empty home, outside network blocked (checked) and a sandbox rule denying `/Users/*/cfb_ratings_lab*` and `/Volumes` (checked on a decoy folder): `make check` exited 0 with 6,892 tests passed, 55 skipped and 0 failed, and the Phase F tests passed with warnings as errors (483). The two added skips are the `test_e2_look13.py` tests. The authorized path of the gated tests was not exercised, and CI has not run.

### Owner acceptance (2026-12-27)

The owner accepted Decision D and Assignment 05A after Codex independently reviewed the isolation fix and the corrected incident disclosure. The implementation and validation closeout are accepted with the documented limitations. The incident history above and the remaining risks in section 11 and section 8 stand. Acceptance does not authorize a declaration, outcome retrieval, scoring or promotion.
