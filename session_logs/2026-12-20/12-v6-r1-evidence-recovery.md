# Session: V6 R1 Week 7 and Week 14 evidence recovery

## TL;DR

- **Worked On:** Decided whether 2026 Week 7 and Week 14 are verified or excluded, with checked evidence, and extended the holdout inventory to record it.
- **Outcome:** Both weeks verified; Weeks 7–15 hold 446 FBS-vs-FBS games. Week 7 `observations` and `scoring_events` reproduce byte for byte from verified pins and pinned code. Week 7 `venues` has a pre-cutoff earlier version identical on every attribute any code reads. The exceptions file feeds only verification gates (owner ruling, disclosed as made after the gap was seen). The Week 7 manifest stamp is provenance, not a forecast input.
- **Plan Contract:** [`docs/plans/2026-12-20/v6-path-to-confirmation.md`](../../docs/plans/2026-12-20/v6-path-to-confirmation.md) (R1)
- **Approval / Status:** Owner approval 2026-12-20 (decisions 1–6). Local commit on `connor/v6-r1-evidence-recovery`; not merged, not pushed.
- **Blockers:** None. One owner-visible judgment: Week 14 verification relies on reading the stop condition as "a reader that feeds forecast information" (see contract R1 result).
- **Next:** Orchestrator merges the branch into local `dev`; amendment 22 states weeks 7–15 verified and 446 games.

**tags:** ["research", "holdout", "evidence", "v6"]

## Context and Decisions

- Inventory before R1: Week 7 unverified on `observations`, `scoring_events`, `venues`, the exceptions file and the manifest stamp; Week 14 unverified on the exceptions file only.
- Read-only on data: no finals of Weeks 7+, no provider call, no 2026 candidate performance, no real forecast or residual. Weeks 0–6 results were read only as inputs to the rebuild derivation they feed. Ledger untouched (13 files).
- Reproduction uses pinned code from commit `57113245` (extracted to a scratch directory) and `pyarrow==20.0.0` (the writer of the pinned objects); with pyarrow 26 the frames are equal but the bytes differ.
- Disclosed interpretations made after seeing the gap: the verification-only ruling; the manifest stamp as provenance; venues identity on every attribute any code reads (the pinned version adds a populated `constructionYear` the earlier lacks, read only by the ingester).

## Work Completed

- Reproduced the two Week 7 scoring objects byte for byte; recorded 47 code files identical at `26ab0b08`, the last commit before the cutoff.
- Found one pre-cutoff venues version (2026-08-11) covering all Week 7–15 venues with identical shared values.
- Searched `src` and `scripts` for every reader of the exceptions file; classified eleven; added a test that fails on any new reader.
- Extended `scripts/research/export_2026_holdout.py` with `--recovery`: it validates dated evidence per input (reproduction, earlier version, ruling), keeps the original unverified rows and raw verdict, writes `evidence_<date>.json` and a per-week verified-or-excluded determination with the population count.
- Two runs with identical hashes (evidence `2d0ec58a…`, export manifest `b5eee0b2…`, inventory.json `6367297b…`, inventory.md `f4f2f820…`); a run without `--recovery` reproduces the earlier inventory hashes.

## Files Modified

- `scripts/research/export_2026_holdout.py` — recovery validation, week determinations, evidence output
- `scripts/research/reproduce_w7_scoring_inputs.py` — pinned-code reproduction of the Week 7 scoring objects
- `tests/test_export_2026_holdout.py` — behavior tests for recovery
- `docs/plans/2026-12-20/evidence/r1-recovery-2026-12-20.json`, `holdout-week-evidence-2026-12-20.json` — evidence inputs and output
- `docs/plans/2026-12-20/v6-path-to-confirmation.md`, `docs/plans/index.md` — R1 result

## Validation

- [x] `uv run pytest tests/test_export_2026_holdout.py` (31 passed)
- [x] Two inventory runs identical; no-recovery run unchanged from the earlier inventory
- [x] Ledger directory holds 13 files
- [x] `make check`, `git diff --check`, `uv run mkdocs build --strict` (see final report)

## Amendments and Blockers

- None to architecture or acceptance.

## Handoff Notes

- **Resume at:** Amendment 22 after the branch is merged into `dev`.
- **Watch out for:** The population (446) depends on the disclosed readings above; amendment 22 must state them as made after the gap was seen. Rerun the exporter with the recovery file to regenerate evidence (`--recovery docs/plans/2026-12-20/evidence/r1-recovery-2026-12-20.json`).
