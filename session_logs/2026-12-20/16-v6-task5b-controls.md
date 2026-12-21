# Session: V6 Task 5b controls (reconstructed after the fact)

## TL;DR

- **Worked On:** Verified and froze the amendment 16 negative controls (`blend_pa_v5`, `add_plc`, `B_perm`) for Phase F, and drafted amendment 23.
- **Outcome:** Control fits frozen under manifest `c52287d163024494ebb444461cd89c5e895d761195b431d242ad12782a883d2b` (code commit `1a7636a9a9efe7ab4ce188482cc67cdcdd680027`). Reproduction anchors at zero gap. Strict point-in-time check passed for `blend_pa_v5` only; `add_plc` and `B_perm` failed it.
- **Plan Contract:** [`docs/plans/2026-12-20/v6-task5b-controls.md`](../../docs/plans/2026-12-20/v6-task5b-controls.md)
- **Approval / Status:** Owner decision: literal amendment 16 governs; strict point-in-time eligibility. Merged to local `dev` (`884beb70`); not pushed.
- **Next:** Amendment 23 registers only `blend_pa_v5` (see log 17).

**tags:** ["research", "phase-f", "controls", "v6"]

> **Written after the fact.** This session produced no log at the time. It was reconstructed on 2026-12-21 from commits `1a7636a9` (controls and point-in-time audit), `932ac1c0`, `9c40fa93` (pin-reading fixes) and `29380515` (amendment 23 draft and freeze record) and the note `v6-task5b-controls.md`. Nothing here is recollection of the session itself.

## What was done

- Added `scripts/research/phase_f_controls.py` and `phase_f_controls_wiring.py` with tests; candidate fits untouched.
- Reproduced each control's registered development result at zero gap (`p_a` look 8 folds 2022 to 2025; `add_plc` look 13; `B_perm` Phase E look 12).
- Point-in-time audit: `blend_pa_v5` passes (its shuffle moves values only among teams of one season-week cutoff); `add_plc` fails for Week 14 recipients (Week 15 merges into the Week 14 stratum); `B_perm` fails (182 of 446 games receive a later week's input).
- Fixes during the session: repository pins served from their pinned revision; each week's score-exception pin read from its own revision.

## Open items it handed on

An owner ruling on `add_plc` and `B_perm`, taken in amendment 23 (excluded, development evidence only).
