# Step 1.5 Track O: Production projection request (G3)

Status (2026-12-24): **approved and executed** ([amendment A11](../2026-12-23/step15-game-history-ledger.md), [evidence](evidence/track-o-production/README.md)). The text below is the request as approved.

## Decision requested

1. **Offline change.** A Production loader for manifests 7 and 8, built from the reviewed Preview tool and keeping the existing Production URL guard. Fix the [four Preview review findings](evidence/track-o-preview/README.md#review-findings-to-fix-before-production). Tests and independent review.
2. **Live load on Production** as `cks_prod_pipeline`, from a fresh read-only R2 download: preflight, load, verify in a new process, repeat.

| Expected | Value |
|---|---|
| Events added / total | 11,248 / 102,815 |
| Head | 8, `b2b88fd9...1dac` |
| Content hash | `a2974a96...0bb47c` |
| Migration | none; Production has 0031 |
| Growth | about 15.6 MB (Preview measured 15,581,184 bytes) |
| Size | last observed 547,110,912 bytes; about 563 MB after, against the 2,147,483,648 byte ceiling for the branch |
| Target | the digest verified at the Track L G3 load |
| Serving and activation data | unchanged, checked by digest |

## Conditions that stop the load

- Production is not at head 6 with 91,567 events and the baseline hash (or, on resume, a verified prefix of the approved chain).
- Target, role, privileges, triggers, migration state or capacity differ from expectation.
- Serving or activation metadata differ from the Track L G3 value. A weekly release since then would cause this; the baseline would need your review.
- A weekly run is queued or in progress.

## Risk

`history.event` is append-only and the pipeline role cannot update or delete. A wrong load cannot be undone by that role. A failed load leaves whole manifests and resumes from the verified prefix.

## Not included

R2 writes, migrations, 0032, catalog changes, website changes, new outcome reads, model evaluation, pushes. The [view defects](step15-track-o-view-defects-proposal.md) stay open and block consumers.
