# V6 Task 5b: amendment 16 controls (verification and freeze)

- **Status:** controls verified and fit-frozen; **blocked** from registration. Amendment 23 is a DRAFT in the [protocol](../2026-11-12/02-offseason-research-protocol.md). No declaration, forecast, 2026 outcome or ledger look exists; the ledger holds 13 files.
- **Branch / code:** `connor/v6-task5b-controls`; `scripts/research/phase_f_controls.py`, `phase_f_controls_wiring.py`, `tests/research/test_phase_f_controls.py`. Candidate fits (`phase_f_fits.py`) are untouched.
- **Scope:** literal amendment 16 governs (amendment 21 is inoperative). Owner decision: keep R1 and the 446-game Weeks 7 to 15 population; use the development controls `blend_pa_v5`, `add_plc`, `B_perm` with no redesign, tuning or simulation. Owner rule: strict point-in-time eligibility, future-week inputs inadmissible even without score information.

## Control fit manifest

Separate from the candidate fits. Prefix `ratings-lab/v1/frozen-fits/phase-f-controls-1a7636a9a9ef/` in the lab, written from clean commit `1a7636a9a9efe7ab4ce188482cc67cdcdd680027`. Manifest SHA-256 `c52287d163024494ebb444461cd89c5e895d761195b431d242ad12782a883d2b`.

| File | SHA-256 |
|---|---|
| `p_a.json` | `482d76a649ae51ec76ccf000d401fd709407b023649dca8713a2124382bbf04d` |
| `blend_pa_v5.json` | `aea3c15bedddf489fddd1dc2971ba04577a520e452ace471abfb0361a697edc4` |
| `add_plc.json` (20 fits) | `7e44a1a4c7b68107a6f3ef7cd32249626787fc163a7059f63759af1042af51b9` |
| `b_perm.json` (definition only; no fit) | `869c1d233133413ec63a83e7aace1a2f0e6e86fd0b2232f0d06bf0d5eda2f9af` |
| `point_in_time.json` | `daa97ca1f1fe74b6ce308a24cf53982ab878b1c7d206ee12095d58678c5c00ab` |
| `strata_2026.json` | `70eacd4b8a509004bc84884ed92bdb817ed49477749cfd8ab31a6aa2de4d3f25` |
| `anchors.json` | `08cdd906da90d13a52d0c1ce41b5a7a616fa5d72f4cb1f341a246221fd8a37d5` |

Reproduce: `uv run python -m scripts.research.phase_f_controls verify --lab-root ~/cfb_ratings_lab_v6 --commit 1a7636a9a9efe7ab4ce188482cc67cdcdd680027`.

## Reproduction anchors (all at zero gap)

| Control | Registered result | Max absolute gap |
|---|---|---|
| `p_a` | look 8 pinned `p_a`, folds 2022 to 2025 (fit through 2024 for 2025) | 0.0 on every fold |
| `add_plc` | look 13 `add_plc_01..20` 2025 predictions (fits through 2024) | 0.0 (rows aligned) |
| `B_perm` | Phase E look 12 2025 `B_perm` win probability and 90% interval (762 rows) | 0.0 |

## Strict point-in-time result

| Control | Verdict | Evidence |
|---|---|---|
| `blend_pa_v5` | PASS | The shuffle moves values only among teams of one season-week cutoff (`check_placebo`). Perturbing every later-cutoff row left all earlier rows' shuffled values unchanged at cutoffs 2022 W3, 2024 W7 and 2025 W10 (14,688, 6,404 and 1,632 later rows perturbed and changed). |
| `add_plc` | **FAIL for Week 14 recipients; needs an owner ruling** | Assigned values are the donor team's profile at the recipient's own kickoff (value-level pass, tested with cutoff-stamped profiles). But the 2026 structure forces a week merge: Week 15 has 1 game (2 rows, below the 4-row minimum) and merges with Week 14 into one stratum `2026:w14-15` (22 rows). Week 14 recipients then receive a Week 15 donor identity in 3 to 4 rows per variant (74 across the 20 variants); Week 15 recipients draw only from Week 14. Weeks 7 to 13 have no week merge. The result holds under every games-played band assumption tried (offsets 0, 1, 2 for the FCS games the pinned schedule omits). Band merges (within a week) are point-in-time safe. Same-week donors with a later kickoff are used (about 560 rows per variant); they are schedule identity only and are reported, not counted as a failure. |
| `B_perm` | **FAIL (incompatible)** | Permuting (g, sigma) across the whole season gives a game another week's g and sigma. On the 2026 population (446 games, machinery order) 182 games (40.8%) receive a later week's input (Week 7: 51 of 59). The development 2025 rows show 345 of 762 (45.3%). Not redesigned. |

Disclosures to carry into any declaration: the 2026 schedule read is identity columns only from the pinned final-close schedule (SHA-256 `d2c01dc0...9fc1`; 446 games match amendment 22 per week); the strata band uses schedule-derived games played, so the real E2 profile bands may differ, which the sensitivity shows does not change the Week 14 and 15 merge.

## Decision for the owner

1. `B_perm` cannot be used as is. Options are outside this task's authority (for example a within-week permutation would be a redesign).
2. `add_plc` needs a ruling: treat the Week 14/15 merge as a future-week input (blocked), or accept that the assigned values are as-of the recipient's cutoff.
3. Amendment 23 stays a draft until those are settled; the Task 5b declaration is not finalized.
