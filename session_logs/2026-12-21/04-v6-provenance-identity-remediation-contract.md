# Session: V6 provenance and identity-alignment remediation contract (planning)

## TL;DR

- **Worked On:** Planning the final Phase F provenance and identity-alignment remediation after Codex accepted the Week 14 root cause; recovering Week 9-12 prediction digests; reverifying the ledger.
- **Outcome:** Prediction-table digests for every Production serving release are retained in the repository and authenticated (canonical `projection_checks` hash equals the activation readback hash); retained rows reproduce registered digests. Evidence hierarchy, 7-task contract, close-week replay defect note and owner decisions written. Ledger: 13 entries, chain unbroken, head `44a22a3d…`.
- **Plan Contract:** [`docs/plans/2026-12-21/v6-provenance-identity-remediation-contract.md`](../../docs/plans/2026-12-21/v6-provenance-identity-remediation-contract.md)
- **Approval / Status:** Proposed; nothing implemented, declaration not built, nothing scored, nothing pushed.
- **Blockers:** Owner decisions in the contract; Production read for Week 15 and `98cfabfd`/`49d16064` rows; Weeks 9-12 rows need a digest-verified rebuild or a named exception.
- **Next:** Owner rulings, then implement Tasks 1-4.

**tags:** ["research", "phase-f", "v6", "provenance", "planning"]

## Work

- `scripts/research/phase_f_served_digest_audit.py` (one `worker-large`, local files only, no database access); evidence `served-digest-audit-2026-12-21.json`.
- One read-only Preview `SELECT` of release metadata and digests (no outcome tables) to confirm Preview now holds only the four final releases.
- `serving-projections.json` files contain outcome tables; only the `predictions` array was decoded, by byte offset.
- Gemini's `n1a-local-release-archive` worktree was not read or changed; its inventory classification was taken from Codex's message.
