# Session: F5 and G1 implementation contracts

## TL;DR

- **Worked on:** Post-close probabilistic research design and Sol-to-Terra handoff.
- **Outcome:** Saved and indexed two approved contracts. G1 may proceed after the verified December 13 close. F5 also requires the development winner freeze.
- **Plan contracts:** [F5 predictive distributions](../../docs/plans/2026-11-29/f5-predictive-distributions.md) and [G1 postgame win expectancy](../../docs/plans/2026-11-29/g1-postgame-win-expectancy.md).
- **Approval / status:** Owner confirmed the choices and both clarifications, then authorized persistence with “go.” Separate local planning commit.
- **Blockers:** No documentation blocker. Execution prerequisites are recorded in each contract.
- **Next:** Open a separate Terra task for the relevant contract once its entry gates are met.

**tags:** ["probabilistic", "f5", "g1", "planning"]

## Context and decisions

Both research merges and Amendment 18 were present on local dev at `c8bf0018`. B and D claim CRPS, D inherits B's scale, E is conditional on the winning model's joint uncertainty, and the upstream mean owner supplies the FCS adjustment. G1 pairs a raw model with a play/drive-enriched diagnostic. Its design excludes points per scoring opportunity. For F5, the selection replay begins in 2022 and needs an explicit earlier-season out-of-fold handoff to satisfy Amendment 10.

The P6 block MDE projection from n observed games to N games needs the factor sqrt(n/N). The historical script uses its reciprocal. The contract corrects future power disclosures and retains the observed interval and Amendment 18 floors.

## Work completed and files modified

Created the two contracts linked above, added their entry gates to the [contract index](../../docs/plans/index.md), and saved this planning log. No research run, data access or production change was part of persistence.

## Validation

- Strict MkDocs build and staged whitespace check recorded before commit.
- Reviewed both contract entry gates, approval metadata, input boundaries, fixture requirements, and the two owner-requested clarifications.

## Amendments and blockers

No protocol amendment. Earlier-fold coverage, F3 availability and E admission evidence are execution dependencies with explicit dispositions.

## Handoff notes

Use one prompt per fresh Terra task after its gates are met.

```text
Use the repository-local implement-plan skill and implement the approved contract at docs/plans/2026-11-29/g1-postgame-win-expectancy.md after verifying the December 13 final close. Treat the contract as authoritative, run its validation, and return to Sol for a material conflict.
```

```text
Use the repository-local implement-plan skill and implement the approved contract at docs/plans/2026-11-29/f5-predictive-distributions.md after verifying the December 13 final close and the development-only F1–F4 winner freeze. Treat the contract as authoritative, run its validation, and return to Sol for a material conflict.
```
