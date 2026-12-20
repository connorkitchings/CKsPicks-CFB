# Session: V6 amendment 22 (Phase F population, claim limits, 2027 role)

## TL;DR

- **Worked On:** Registered protocol amendment 22 and mirrored it in `protocol.yaml`, before any 2026 outcome is accessed.
- **Outcome:** Phase F population is 2026 Weeks 7–15 (446 FBS-vs-FBS games); Weeks 0–6 excluded. The amendment carries the power disclosure, the claim limits (no Weeks 0–4 claim on 2026), the 2027 role, the exposure disclosure, three interpretations disclosed as made after the gap was seen, the "clears" definition without the weeks 0–4 condition, and the governance gap (amendment 16 governs until control v2).
- **Plan Contract:** [`docs/plans/2026-12-20/v6-path-to-confirmation.md`](../../docs/plans/2026-12-20/v6-path-to-confirmation.md) (Amendment 22)
- **Approval / Status:** Owner decisions 1–4 of 2026-12-20. Local commit on `connor/v6-amendment-22`; not merged, not pushed.
- **Blockers:** None. Owner-visible judgments are listed in the contract result entry.
- **Next:** Orchestrator merges the branch; control validation v2 gets its own pre-registration commit and one run.

**tags:** ["research", "protocol", "amendment", "v6"]

## Context and Decisions

- Documentation and YAML only. No 2026 outcome, label, forecast or residual accessed; ledger untouched (13 files); no code changed.
- The amendment text follows the amendment 19 to 21 format (previous, revised, why it is not a loosening).
- Week 7 market coverage: no new rule; existing rules cited (missing coverage does not block; market is L2 only; identical coverage).
- The brief's wording on V5's Weeks 0–6 record ("October Stage 6B reconstruction"; "Weeks 0–4 never forecast in real time") is not stated in any reviewed document, so the entry records only what is supported: amendment 7 exposure, V5's public record, no pre-cutoff manifest, Weeks 0–3 recorded as verified replay and Week 5 as live in `docs/status_history.md`.
- The pooled Weeks 0–4 gate of amendment 19 is removed from the 2026 gates only; it moves to 2027.

## Files Modified

- `docs/plans/2026-11-12/02-offseason-research-protocol.md` — amendment 22 entry
- `conf/research/offseason_2027/protocol.yaml` — new keys and two updated `phase_f` values
- `docs/plans/2026-12-20/v6-path-to-confirmation.md`, `docs/plans/index.md` — result entry and status

## Validation

- [x] `git diff --check`, `uv run mkdocs build --strict`, YAML parses (population 446 equals the sum of per-week counts)
- [x] Related tests (no test pins the amendment keys)

## Handoff Notes

- **Resume at:** Control validation v2 pre-registration, after this branch is merged.
