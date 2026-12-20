# Session: V6 claim-control validation v2

## TL;DR

- **Worked On:** Revised and ran the claim-control validation once under a pre-registration committed before the run.
- **Outcome:** **FAIL.** Amendment 21 (revised) is not operative; literal amendment 16 governs Phase F; the decision returns to the owner. Receipt `ratings-lab/v1/runs/claim-control-validation-v2-a62dcf01b071/receipt.json` (SHA-256 `5e515c8b275ce6129f3cf4c4c67821fd7a3753179cf6bbe7cd57ba9e59c5cd0d`).
- **Plan Contract:** [`docs/plans/2026-12-20/v6-path-to-confirmation.md`](../../docs/plans/2026-12-20/v6-path-to-confirmation.md) (Control validation v2); [pre-registration](../../docs/plans/2026-12-20/v6-control-validation-v2-preregistration.md)
- **Approval / Status:** Owner decision 4 of 2026-12-20. Local commits on `connor/v6-control-v2`; not merged, not pushed.
- **Blockers:** Owner decision on how Phase F proceeds without an operative control.
- **Next:** Orchestrator merges the branch; owner decides.

**tags:** ["research", "control", "validation", "v6"]

## Context and Decisions

- Spec fixed by the owner: V4 as the Monte Carlo SE of the mean control loss (limit 0.02), 100 variants, S2/S3 sized by a fixed formula (3 x the RMS of the real increment per target, chosen as the smallest integer multiple with weakest analytic per-target power at least 0.95), S6 reported not scored, no weeks 0-4 condition, 2025 weeks 7-15 (465 games), 500 replicates.
- Gaps filled minimally and recorded in the pre-registration: SD with ddof 1; S2 direction = real mean shift sign; S3 factor rescales the real slope term; target-space construction; replicate noise tag `claim_control_validation_v2`; receipt stage `claim-control-validation-v2`; the pre-registration file is hashed in the receipt.
- No dry run on the real structure before the pre-registration commit; only descriptive increment statistics and the analytic power calculation.
- One run, no rerun. A pre-registered disclosure noted the blend's V3 criterion was likely to fail at 465 games; the V4 expectation (about 0.015) was exceeded only in S3, where the enlarged increment inflates the variant spread.
- Not decided: whether Phase F proceeds under amendment 16 alone.

## Files Modified

- `src/cks_picks_cfb/ratings_lab/claim_control.py`, `scripts/research/claim_control_validation.py`, `tests/research/test_claim_control.py`
- `docs/plans/2026-12-20/v6-control-validation-v2-preregistration.md` (new), `v6-completion-contract.md` (results), `v6-path-to-confirmation.md`, `docs/plans/index.md`
- `conf/research/offseason_2027/protocol.yaml` (status of the v2 run only; amendment 21 text untouched, still inoperative)

## Validation

- [x] Focused tests (21 pass); `make check` passed ruff, contracts, quality, pytest and mkdocs; the web lint step failed only because `web/` dependencies are not installed (`eslint: command not found`)
- [x] `git diff --check`, `uv run mkdocs build --strict`, ledger directory holds 13 files
