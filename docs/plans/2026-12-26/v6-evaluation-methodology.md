# V6 evaluation methodology contract (W2 Phase 2)

- **Status.** Approved 2026-12-26 ([owner decisions](#owner-decisions) A and B). The [feasibility audit](v6-feasibility-audit.md) covers the frozen 445 games. [Amendment 25](../2026-11-12/02-offseason-research-protocol.md) was registered 2026-12-27 (C) and governs. The [offline implementation](../2026-12-27/v6-amendment-25-offline-implementation.md) (D) passed independent review and was pushed in `63bc08d8`. **Declaration and scoring paused 2026-12-28.** The [broader replay proposal](../../planning/project-roadmap.md#foundation-and-replay-review) requires a separate decision. The original recommendation below records the narrower scope.
- **Created:** 2026-12-26
- **Scope:** how V6 is evaluated against V5 on 2026, and what that means for 2027. No infrastructure work is proposed.
- **Unchanged by this contract and the registration:** amendments 1 to 24 and their `protocol.yaml` entries, code behavior, frozen forecasts, the ledger and the 445-game population.

## Recommendation

**Score the already-frozen forecasts as an equal-information, point-in-time comparison. Keep served-forecast parity as a descriptive audit, not a gate. Run the clean test prospectively in 2027.**

Phase F (the one-time 2026 test of V6 against V5) is blocked by amendment 24, which requires proof of the V5 forecast actually served for all 445 games. Under amendment 24 that proof cannot reach 445: two Week 7 games kicked off before any Week 7 forecast was published ([readiness review](../2026-12-21/v6-phase-f-readiness-review.md#f2-week-7-four-games-not-covered)).

### Two evaluations, two questions

The revised evaluation is a different evaluation, not a new way of passing the old one.

| | As-served evaluation (amendment 24) | Equal-information evaluation (this contract) |
|---|---|---|
| Research question | Does rebuilt V6 beat the V5 forecasts that were published? | Given the same point-in-time information, does V6 forecast better than V5? |
| Status | Registered and **blocked** under its own evidence requirements (189 of 445). Not scored, not withdrawn, not satisfied | Registered 2026-12-27; not implemented or scored |
| Text | Amendment 24, its clause, its `protocol.yaml` mirror and the gate evidence stay as they are | Amendment 25 |

The as-served question stays unanswered. Both evaluations would score the same numbers, so once the equal-information look is taken, a later as-served run could add publication evidence but **no second independent test**.

> Clarification (2026-12-27, at registration): the statements here and under "The two evaluations" that both would score the same numbers hold only where V5 as served equals the frozen V5 column. The evaluations share the frozen candidates and population. That equality is demonstrated for 189 games and unverified for 256. A later as-served run would still not be an independent statistical test.

**Why the evidence requirement changed.** Amendment 24 (2026-12-21) required served-forecast evidence for all 445 games before any declaration. The outcome-blind [gate v2](../2026-12-21/v6-provenance-identity-remediation-contract.md#implementation-results-2026-12-21) then failed: 189 games proven, 251 with digests but no retained rows, 5 uncovered. The [readiness review](../2026-12-21/v6-phase-f-readiness-review.md) found that two games were never served, so the requirement cannot be met on this population. The change was made **after** that failure was seen and **before** any candidate outcome on Weeks 7 to 15 was read.

### What already exists

- One frozen forecast set holds V5 and every candidate for all 445 games: game file `5f9fc3f6…`, team file `a14b4e58…`, manifest `090f2df2…` ([Task 5b note](../2026-12-20/v6-task5b-forecasts.md), run `rerun-a`).
- Every model was forecast from each week's own pre-cutoff pins, with results of earlier weeks only.
- Football-input timing is recorded as verified, with no unproven input, for every week 7 to 15 ([week evidence](../2026-12-20/evidence/holdout-week-evidence-2026-12-20.json), `2d0ec58a…`).
- V5 in that set equals the retained served rows, to 1e-9, on the 189 games where they survive ([gate v2](../2026-12-21/evidence/served-parity-gate-v2-2026-12-21.json), [Week 14 audit](../2026-12-21/v6-week14-parity-root-cause.md#isolated-or-systemic)).
- The ledger holds 13 looks and no Phase F result directory exists (checked 2026-12-26).

### The two evaluations

The scoring function (`evaluate` in `scripts/research/phase_f_machinery.py`) compares each candidate with the V5 column of the frozen file. An as-served run that passed its gate (equality at 1e-9) would therefore score **the same numbers**. It adds an attestation about publication, not different predictive evidence.

| | As served (amendment 24) | Equal information (recommended) |
|---|---|---|
| Question | Does rebuilt V6 beat what V5 published? | Given the same information, which forecasts better? |
| Symmetry | No: V6 was never served | Yes |
| Games provable today | 189 of 445 | 445 of 445 |
| Still needed | Sealed retrieval of 30 R2 objects, rebuild of 4 releases (may fail), a Production read, legacy Week 7 bytes, population cut to 443 or 441 | Scoring authorization and a small code change |
| Failure mode | Permanently blocked at 445 | Scores, with the limits below |
| Use for 2027 | Audit of the public record | Model selection |

### Limitations

1. **Not blind forward evidence.** The candidates were designed after these games were played, using 2015 to 2025 data. V5's 2026 record was public. The Week 15 score and some cumulative V5 records were seen ([exposures](#exposures)).
2. **It relaxes an evidence requirement** for the evaluation that will run, after the registered one proved unsatisfiable. No numeric threshold changes and no Week 7 to 15 candidate outcome has been read. The protocol bars loosening a threshold after a 2026 residual has been viewed, and Weeks 0 to 6 residuals were viewed on 2026-11-15 (amendment 7). This changes an evidence requirement rather than a threshold, but it is a relaxation and is recorded as one.
3. **It is not evidence of what was published.** The public record is unverified against it for 256 games: Weeks 9 to 12 (251), four Week 7 games and the Week 15 game. A rebuilt V5 forecast could differ from the published one there.
4. **Week 7 is weaker.** Four of its games have no V5 forecast in the retained release chain (two of them never had one before kickoff), and its manifest was stamped after its cutoff (amendment 22 interpretation).
5. **V5 has no neutral-site rule**, so its forecast at the 9 neutral games depends on which team is labelled home.
6. **Intervals rest on 9 season-week blocks** and may be too narrow.
7. **R0, an input to the candidates, is verified for 2026 only against synthetic fixtures** (amendment 23).
8. **Adoption is unlikely whatever the result.** The stack and finalist B have no eligible control and are not adoptable. The blend's control shares half its mean with the blend, so it will probably clear whenever the blend does. Margin power is about 0.25 to 0.40 and total power about 0.85 to 0.95 (amendment 22; optimistic).

Scoring therefore buys a first out-of-development estimate, evidence for choosing the 2027 shadow models, and the protocol's permission to refit on 2026. It does not buy a 2027 production switch.

### Minimum additional evidence

No further evidence about the forecasts is needed. The only new data is the outcomes, read inside the scoring step.

| Required before scoring | Not required |
|---|---|
| [Amendment 25](../2026-11-12/02-offseason-research-protocol.md), registered 2026-12-27 | Recovering or rebuilding Weeks 9 to 12 |
| The [code change](#implementation-after-approval) and a synthetic rehearsal | Production reads, the legacy Week 7 file |
| A declaration commit, then the exact text `Authorized: score Phase F.` | Roadmap Steps 1.6 to 1.8, the close-week replay fix, website work |
| A hash-verified read of the pinned final-close `finals` and schedule objects, inside scoring only (their retrievability has not been checked) | Appending the held outcomes to the game history ledger |

A private backup of the local lab outputs is advisable, not required.

## Evidence classes

| Class | Contents | Used here | Supports |
|---|---|---|---|
| A. Published record | Forecasts as published, original lines, publication provenance. Results and corrections are appended, never overwritten | Served-parity audit (189 of 445) | What the site showed |
| B. Point-in-time evaluation | Forecasts from pinned pre-cutoff inputs, the same boundary for every model | **Phase F** | Comparative predictive ability. Not blind forward evidence |
| C. Prospective | Forecasts frozen and preserved before kickoff | 2027 | The clean test |

No result is relabelled upward. The [game history ledger certification](../2026-12-25/evidence/step15-0032/README.md#coverage-and-limitations) reports original publication for 2026 Weeks 0 to 6 and for no 2025 target, and it does not cover Weeks 7 to 15, whose outcomes are held. It is a class A store and supplies nothing Phase F needs.

## Draft amendment 25 (superseded)

**Superseded 2026-12-27.** The [registered amendment 25](../2026-11-12/02-offseason-research-protocol.md) replaces this draft and differs from it, including on recovery after a failure and on the exposure disclosures. The draft is kept as history and has no force.

> ### Amendment (DRAFT, NOT REGISTERED) 25: Phase F equal-information evaluation
>
> Source: this contract. Previous state, revised state. No numeric threshold changes. Earlier amendment text is not edited. **To be registered before any 2026 outcome is accessed for any Phase F candidate.**
>
> - **25. Research question and comparator.**
>   - Previous: amendment 19 names Operational V5 as "the forecast served at each pre-week cutoff"; amendment 24 defines that as the served Production release and requires tier 1 to 3 evidence for all 445 games. That evaluation is blocked (189 of 445) and cannot reach 445, because two games were never served.
>   - Revised: Phase F scores a **different, equal-information evaluation**: given the same point-in-time information, does a candidate forecast better than Operational V5. Its comparator for each game is Operational V5 computed from the inputs pinned for the game's week at that week's registered pre-week cutoff, in the pre-cutoff schedule's orientation: the V5 column of the frozen forecast set (game file `5f9fc3f627aff60b537e50497a80eaee185164436c00469c90a322a6708a2f72`, team file `a14b4e58770491dfc50789d029ead751d7b7432c8fa4f2462eb4f225a20bcb02`, manifest `090f2df2d2f731178d67b8e434a42654da07b8b6bd666a6fa2687e4bb299f684`). Amendment 24's comparator rule, tiers and gate, and the "served" wording of amendment 19, do not govern this evaluation.
>   - Preserved: amendment 24 and its as-served evaluation remain registered and blocked under their own evidence requirements. They are not withdrawn, satisfied or reinterpreted, and a later as-served run would not be a second independent test.
>   - Unchanged: the 445-game population, candidates, controls and control requirements, Holm families, thresholds, gates, eligibility and adoption rules, and the frozen files.
>   - Claim limit: the result is a point-in-time historical evaluation. It is not a clean prospective evaluation and not evidence of what was published for all 445 games.
>   - Disclosures: the exposures listed in this contract; the question was changed after the served-parity gate was seen to fail.
>   - The unregistered drafts numbered 25 to 28, including the 443-game mask, are dropped.

## Rules

- **Market.** Lines are not an input, a gate or a selection criterion. Any market comparison is a later descriptive table on identically covered games, with cutoff-time and closing lines reported separately (amendment 5). Week 7 has no eligible line and is excluded from it or shown both ways (amendment 22).
- **Missing line.** It affects betting-evaluation eligibility only, never raw-forecast eligibility. The public record's grading rule in [`record_methodology.md`](../../modeling/record_methodology.md) does not change, and Phase F grades no picks.
- **Identity.** Outcomes are aligned by stable team id to the declared pre-cutoff orientation, as the existing loader does. A swapped pair is reoriented and listed; any other difference refuses.
- **Neutral sites.** Neutral games use the pre-cutoff orientation and are also reported separately. A neutral-site symmetry test is a requirement for future candidates, not a change to V5 or the frozen candidates.
- **Corrections.** Outcomes are pinned by hash and scored once. Later provider corrections are appended as notes and never rescored. A failure after the started marker spends the attempt unless the owner rules that the defect was purely mechanical; the original receipt is kept, and any rerun would need its own reviewed code change.

## Sensitivity tables declared before scoring

Descriptive readouts under amendment 20: committed before they run, produced after the registered look, and they decide nothing. Each shows, per candidate and control and per target, the game count, the number of season-week blocks, both MAEs and the mean gain. The first three subsets also show the registered 95% block interval. The neutral-site and per-week tables show **no interval**.

| Table | Games |
|---|---|
| Games whose V5 forecast is verified as served | 189 |
| Without the four early Week 7 games (`401871053`, `401871054`, `401871067`, `401871068`) | 441 |
| Without neutral-site games | 436 |
| Neutral-site games only, in 4 blocks (Week 9: 2, Week 10: 1, Week 14: 5, Week 15: 1) | 9 |
| Per week, without intervals (one block each) | 59, 56, 56, 62, 67, 66, 69, 9, 1 |

Nine games in four blocks cannot support an interval or a conclusion about neutral sites. The neutral-only figures are reported to one decimal place, as description.

## Amendment map

| Amendments | Effect on Phase F |
|---|---|
| 1 (Operational V5 comparator) | Carried. Amendment 25 states how it is computed |
| 2, 15 (intervals), 5 (market), 12, 13, 17 (power, families, ledger), 20 (readouts) | Carried |
| 3, 4, 6, 7, 8, 10 (development evidence, exposure, populations, selection) | Carried as history and disclosure |
| 9, 11 (P3 forward test and offsets) | Carried; outside Phase F |
| 14 (finalist cap), 18 (probability targets) | Carried |
| 16 (negative control) | Carried and governing |
| 19 (candidates and decision rule) | Carried. Its "served" comparator wording stays with the as-served evaluation |
| 21 (claim-matched control) | Inoperative, unchanged |
| 22 (population and claim limits), 23 (controls, 445 games) | Carried |
| 24 (served comparator and tiers) | Preserved: its as-served evaluation stays registered and blocked. It does not govern the equal-information evaluation |

### Readiness-review items

| Item | Decision under this approach |
|---|---|
| D1 (cut to 443), D2 (legacy Week 7 publication) | Not needed |
| D3 (30 R2 objects), D4 (rebuild policy), D5 (Production read) | Not needed |
| D6 (exposure ruling) | Recorded as a disclosure inside amendment 25 |

## Exposures

None can be undone.

- 2026 Weeks 0 to 6 were scored on 2026-11-15 (amendment 7; amendment 22 disclosure). Week 6 scores and a record line were later printed again (amendment 24).
- V5's public 2026 record.
- The Week 15 game's final score and cumulative V5 spread and total records, printed from `docs/status.md` on 2026-12-21 ([readiness review](../2026-12-21/v6-phase-f-readiness-review.md#disclosures)). The same lines were in scope of the 2026-12-25 strategic review.

- On 2026-12-26 the nine weekly schedule pins, which carry earlier weeks' scores, were downloaded in full from Preview R2 in two runs, one after remote operations had been ruled out. Only identity columns were decoded and no score was seen ([audit](v6-feasibility-audit.md#departure-from-the-bounds-remote-reads)).

All of these follow the forecast freeze of 2026-12-20 or concern the incumbent only. No candidate result on Weeks 7 to 15 has been computed.

## 2027 strategy

- **Production.** V5 is the operational default. Confirmation is never adoption: promotion needs the existing eligibility requirements (margin **and** total confirmation, a registered control that clears no target) and a separately approved promotion contract. Only the blend can currently qualify.
- **Independence from 2026.** The 2027 strategy and registration do not wait for Phase F and work under every 2026 result, including no result.
- **Shadow forecasts.** Freeze each surviving candidate before kickoff every week. A candidate that fails its 2026 score ends and is not tuned and rerun. If Phase F is not scored before 2027 Week 0, shadow the blend, the stack and B.
- **Registration.** Before any 2027 outcome, one amendment fixes candidates, hypotheses, gates, power, whether shadows use the through-2025 fits or the permitted 2021 to 2026 refit, and an eligible control for the stack (without one the stack can never be adopted). P3's forward test is unchanged.
- **Expectation.** One season is unlikely to settle margin: the amendment 22 estimate for a 775-game season is about 0.5 power. 2026 and 2027 are not pooled, so the margin decision rule must be chosen at registration.

| Phase F label | 2027 action |
|---|---|
| `confirmed_stack` | V5 serves. Shadow the stack and blend; register a stack control |
| `confirmed_blend` | V5 serves. If the control clears no target, a promotion contract may be proposed; the blend is shadowed until one is approved |
| `v5_retained_stack_descriptive` | V5 serves. The blend ends; shadow the stack |
| `partial_confirmation` | V5 serves. Shadow the partially confirmed candidate; 2027 supplies its early-week and margin tests (amendment 22) |
| `unsuccessful` | V5 serves. Both point candidates end; 2027 tests P3 and anything newly registered |
| No label (not scored, or the attempt was spent without a result) | V5 serves. If unscored, shadow the blend, the stack and B. After a spent attempt the owner rules on their status before registration |

B follows its own probability result. B uses the blend's mean, so the registration must say what happens to B if the blend ends.

## Owner decisions

| | Decision | State |
|---|---|---|
| **A** | Adopt the equal-information, point-in-time comparator as the preferred methodology | **Approved** 2026-12-26 |
| **B** | Accept the documented limitations and prior exposures | **Approved** 2026-12-26, with the refinements below |
| **C** | Register amendment 25 | **Approved** 2026-12-27; [registered](../2026-11-12/02-offseason-research-protocol.md) |
| **D** | Implement offline, tested on synthetic data | Not decided. **Next** |
| **E** | Build the declaration, including the read of the nine schedule pins | Not decided |
| **F** | Score Phase F (exact text `Authorized: score Phase F.`), including the outcome reads | Not decided |

Each of C to F needs its own approval. None implies the next.

Refinements attached to B, all incorporated above:

1. The as-served evaluation stays blocked under its registered requirements, its text is preserved, and the change of question and its reason are recorded.
2. An outcome-blind feasibility and evidence audit runs before registration.
3. All thresholds, control requirements, multiplicity corrections, eligibility rules and the 445-game population are unchanged. The result is not a clean prospective evaluation or evidence of publication.
4. The nine neutral-site games are a descriptive sensitivity with their size and block count disclosed.
5. V5 stays the operational default, promotion needs the existing requirements and a separate contract, and the 2027 strategy works under any 2026 result.

## Implementation after approval

This contract authorizes no code change, remote read or outcome read.

**Under C (registration, done 2026-12-27):**

1. Register amendment 25 in the protocol with clause markers and mirror it in `protocol.yaml`.

Registration alone fails three tests in `tests/research/test_phase_f_comparator_binding.py`, which pin the protocol Markdown and YAML hashes. The C approval therefore covered updating the two `EXPECTED_PROTOCOL_*` file-hash constants and that test. The hash split with D: C updated the two file hashes; D adds the amendment 25 clause hash and markers and moves `comparator_binding` to them.

**Under D (offline implementation):**

2. In `scripts/research/phase_f_machinery.py`: move `comparator_binding` to the amendment 25 markers and clause hash, state the comparator in `decision_rules`, and add the lineage record amendment 19 requires.
3. In `scripts/research/phase_f_forecasts.py`: stop `cmd_declare` requiring the served gate for this evaluation. The gate script and the amendment 24 clause stay.
4. Add what does not exist yet: a `score` command, a real outcome reader (the default reader refuses), the sensitivity readout, and an explicit schedule-pin reader in place of the ambient `.env` default.
5. Rehearse on synthetic outcomes, with credentials removed.

**Under E:** read the nine schedule pins (remote, or from a local mirror whose creation is itself an authorized read) and commit the declaration. **Under F:** wait for the authorization text, then score once.
