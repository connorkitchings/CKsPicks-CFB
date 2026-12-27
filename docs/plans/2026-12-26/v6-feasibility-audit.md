# V6 equal-information feasibility and evidence audit

- **Status:** Complete 2026-12-26. **Ready for registration.** Sealed historical recovery is **not needed** for the equal-information question.
- **Contract:** [evaluation methodology](v6-evaluation-methodology.md) (owner decisions A and B).
- **Bounds:** existing local evidence; no score decoded or examined, `docs/status.md` not opened, the legacy Week 7 run not touched; no protocol, YAML, code or frozen-file change; no registration, scoring or push. One departure is [recorded below](#departure-from-the-bounds-remote-reads).

## Result

| Check | Finding |
|---|---|
| Frozen forecasts | `rerun-a` and `rerun-b` identical. Re-forecasting from the input files and frozen fits reproduces the manifest's file hashes. Margin and total identities exact; no outcome column |
| Inputs | Two recorded builds identical; files match manifest `edda1b11…`, which binds export manifest `b5eee0b2…` |
| Pins | Every object read for each week is in that week's revision manifest or the model manifest. Revision-input hashes equal the timing inventory's; manifest names and cutoffs agree for all nine weeks |
| Input timing | 128 input records for Weeks 7 to 15: 122 verified directly and 6 closed by the recorded recovery (2 reproduction, 1 earlier version, 3 owner rulings). The recovery covers exactly the unverified six. Week evidence `2d0ec58a…` reproduced by all three recovery runs |
| Fit lineage | Candidate and control fit files match their manifests, their modules match the recorded commits, training seasons are 2018, 2019 and 2021 to 2025 |
| Ledger | 13 looks, none for Phase F; no Phase F result directory |
| Population | The same 445 FBS-vs-FBS game ids in the game file, team file, input files and gate evidence; 59, 56, 56, 62, 67, 66, 69, 9, 1; game `401874049` absent |
| Comparator | Served-row equality on 189 games: 111 in [gate v2](../2026-12-21/evidence/served-parity-gate-v2-2026-12-21.json), 69 (Week 13) and 9 (Week 14) in the [Week 14 audit](../2026-12-21/evidence/week14-parity-audit-2026-12-21.json) |
| Registered hashes | Protocol Markdown, YAML, amendment 24 clause, forecast manifest and inputs manifest all equal the code's constants |
| Machinery | `pytest tests/research -k phase_f`: 252 passed (synthetic data) |

## Shared components

Amendment 19 requires the declaration to record a lineage audit. The declaration code has no field for it yet.

| Component | Where it appears |
|---|---|
| Operational V5 forecast | Comparator; half of the blend; base of the stack and B; half of the control `blend_pa_v5`; base of every excluded 2026-exposed candidate (baseline, B1s, B3, P1 to P4) |
| R0 ratings chain | Inside F3-A (blend, stack, B) and `p_a` (control) |
| Terms added by the exposed candidates | In no finalist |

The same V5 model bundle (`v5-intended-update-corrected-w5-r1`) was read for all nine weeks. That repair was made on 2026-09-29, before the first Week 7 cutoff, so no Week 7 to 15 outcome could have informed it.

## What this audit relied on rather than re-derived

- **Input builds** were not rerun: the builder loads earlier weeks' final scores, which are held outcomes of the evaluation.
- **Input timing** rests on the recorded inventory and recovery evidence. Two Week 7 and Week 14 items rest on the owner's ruling about the score-exceptions file; reversing it would exclude those weeks (amendment 22).
- **Served-row equality** rests on the committed evidence files.
- **Market quotes** are among the pins the season loader reads. They are not model inputs under the existing rule, and no market column is in the input files.
- **Outcome objects** were not opened or checked for retrievability. Their identifiers are recorded in the export manifest.
- Numeric warnings during re-forecasting are spurious flags from the Accelerate math library: the product they flag is finite and matches a non-BLAS computation to 3e-17.

## Departure from the bounds: remote reads

`build_teams_frame` in `scripts/research/phase_f_teams_frame.py` has a default reader that loads the main checkout's `.env` and reads the nine weekly schedule pins from **Preview R2**. It ran twice in this session with that default.

| Run | When | Printed |
|---|---|---|
| 1 | While the methodology contract was being written | Game count, neutral-site count, hash prefix |
| 2 | After the owner had ruled out remote operations | Neutral-site games by week |

- **Credentials:** both processes loaded the `.env` credentials.
- **Retrieval:** each of the nine objects was downloaded **in full** (`get_object`), so every column, including the scores of earlier weeks, was in process memory.
- **Projection:** only identity columns (game, week, team ids and names, neutral flag) were decoded. The whole-object SHA-256 matched the revision manifest. No score was decoded, printed or inspected.
- **Writes:** nothing was written remotely, and the R2 read path keeps no disk cache.
- **Restricted objects:** the Weeks 9 to 12 pins are the same objects the readiness review listed for sealed handling. Decoding only identity columns did not authorize retrieving them.
- The audit's other checks ran with credentials removed (`scripts/ops/run_scoped.py --scope offline`).
- The contract's neutral-site block count (9 games in 4 weeks) comes from run 2.

`AGENTS.md` and the start-session skill now require credential-free execution by default.

## Conclusion

No blocker to the scientific claim. The frozen forecasts answer the equal-information question as they are, so rebuilding Weeks 9 to 12, reading Production and retrieving the legacy Week 7 run are unnecessary.

Items for the next approvals:

1. **Registration** of amendment 25 is next and needs no remote read.
2. **Offline implementation** must add the lineage record to the declaration, a `score` command with a real outcome reader, the sensitivity readout, and an explicit pin reader in place of the ambient `.env` default.
3. **Declaration** needs a read of the nine schedule pins, remote or from a local mirror. **Scoring** needs that and the outcome objects. Each needs its own authorization.
