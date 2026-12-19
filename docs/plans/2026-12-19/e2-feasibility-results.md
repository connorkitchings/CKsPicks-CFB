# E2 feasibility results (non-scoring)

- **Status:** In progress (execution started 2026-12-19).
- **Contract:** [E2 feasibility contract, revision 2](e2-feasibility-contract.md), pinned at commit `baeba06d33f5daee0a53d79de1e191515698b12f`, file SHA-256 `4ab6b9736063e437052d46e44f1aad4674c99c72fca05b5cbd3aeef0ef1c5c4e`. The contract file is never edited during execution; status and results live only in this document and in the plans index row.
- **Authorized:** the non-scoring work in contract §2 and §15 only. Not authorized: look 13 or any other ledger look, any statistic computed from a 2022–2025 outcome, real fits for 2023–2025, Phase F, 2026 data, Production or Neon changes, pushes, specification changes.

## Implementation clarification (owner-approved 2026-12-19)

**Rule.** The reliability estimate `r_S` (contract §3.3) is handled as follows for each measurement input and each measurement season S:

| `r_S` | Handling |
|---|---|
| `r_S ≤ 0` | **Stop.** The input is unavailable for S. The value is recorded and nothing is substituted. |
| `0 < r_S ≤ 0.05` | `k_S = m̄_S (1 − r_S) / r_S` is finite and positive. `F_u^(S)`, `λ_S` and `π` are computed normally from that `k_S`. Current-season rows take the prior-only branch (`x̂ = π`, state `prior_only`). |
| `r_S > 0.05` | The standard formula and the standard shrinkage `x̂ = (n·a + k_S·π) / (n + k_S)`. |

The code guards against division by zero and against negative `k`.

**Rationale.** Contract §3.3 says the prior-only branch applies when `r_S ≤ 0.05` and also defines `k_S = m̄_S (1 − r_S)/r_S`, which is undefined at `r_S = 0` and negative below it, while §3.4 needs `k_S` to rebuild `F_u^(S)` for earlier seasons even when the current rows run prior-only. The clarification fixes both gaps without a new scientific choice: a non-positive reliability carries no usable signal and stops (consistent with the §3.3 and §13 rule that an input with an unusable construction is a stop), and a small positive reliability keeps a finite pseudo-count so the historical prior is still built by the frozen §3.4 rule.

**Relation to the frozen sections.** It adds no threshold and changes no frozen number in §§3.3–3.5. It only specifies the behavior at and just above zero, which the contract leaves open. The contract file is unchanged.

**Provenance.** This section is committed before the first real measurement run. Every measurement-derived receipt carries a `clarifications` block with this text, its date, and the commit and file SHA-256 of this document as committed with the clarification.

## Implementation notes (not scientific changes)

- **Sack flag (2026-12-19, before any real stage was published).** The first loader flagged any play whose text matched `\bsack`, which also matches fumble recoveries, safeties and penalties. A read-only dry run therefore failed the contract's 100% check on "Sack" plays (agreement 0.91–0.93). The contract's check (§3, §12 item 5) is on plays coded "Sack", so the flag now uses `play_type` only. Plays coded "Sack" had `dropback = 1` in 100% of cases in that dry run. This is an implementation defect in the first loader, fixed under the same specification; no threshold changed.
