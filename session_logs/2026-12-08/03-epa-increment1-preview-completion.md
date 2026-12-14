# Session: EPA Increment 1 completion with read-only Preview reads

## TL;DR

- **Worked On:** Completing the cfbfastR EPA pilot's input audit with read-only Preview reads.
- **Outcome:** Increment 1 is complete with no stop gate. Six Silver plays partitions and the corrections parent are pinned. The local 2021 v1 rebuild matches the pinned v1 cell for cell, v1 and v2 agree outside the collision game, and the provider-keyed clock join is one-to-one.
- **Plan Contract:** [cfbfastR EPA pilot](../../docs/plans/2026-12-08/cfbfastr-epa-pilot.md#increment-1-results)
- **Approval / Status:** The owner approved loading only the five `CFB_R2_PREVIEW_*` variables for read-only use. Increment 1 is complete.
- **Blockers:** None.
- **Next:** EPA Increment 2: model pinning, the Python adapter and R fixtures, in its own session.

**tags:** ["research", "v6", "epa", "data"]

## Context and Decisions

The earlier audit was partial because the shell had no Preview credentials. This session loaded only the bucket, account ID, access key, secret key and endpoint variables from `.env`. It did not use `_lake_source`, which loads the whole file. All writes went to the local lab root (create-once mirrors and one stage) and to the repository's evidence files.

## Work Completed

- `15c87ac9` adds `scripts/research/epa/preview_completion.py` and its offline tests. The job raises on any SHA or lineage mismatch before writing anything. It records diagnostic failures as stop gates instead.
- The single run from that clean commit pinned 2015–2019 and 2021 `plays`, all matching the census on URI, rows and SHA. It also confirmed that the shared parent `856e1bac…` is `data_corrections`.
- In 2021, the rebuilt v1 (150,827 rows) has no differing cells. The parquet bytes differ, but that is serialization only. V2 has 150,828 rows and is stored as lab stage `epa-byplay-v2-2021-dee7d8891103`. In game `401310699`, v1 keeps provider play `-217` and drops `-218`, as the census predicted.
- The clock join matched all 150,828 v2 rows with no duplicate keys. Among eligible regulation scrimmage plays, the clock is missing on 4.51% and out of range on 26. Down, distance, yards to goal and scores are never null in raw `plays`.
- `7629f866` records the results in the contract, roadmap and plans index.

## Files Modified

- `scripts/research/epa/preview_completion.py`, `tests/test_epa_preview_completion.py`
- `docs/plans/2026-12-08/cfbfastr-epa-evidence/preview-completion.{json,md}`
- The pilot contract, `docs/planning/v6-roadmap.md` and `docs/plans/index.md`

## Validation

- [x] 18 focused tests passed (`tests/test_epa_preview_completion.py`, `tests/test_epa_input_audit.py`). Ruff check and format are clean.
- [x] `make check`: ruff, contracts, quality, 2,801 Python tests (27 skipped), strict MkDocs, web lint, typecheck and publication tests passed in the worktree. The worktree has no `web/node_modules`, so the dependencies were linked in temporarily. Turbopack cannot build through that link, so the web build and the 14 noon-dispatch tests ran in the main checkout. This branch makes no changes in `web/` or `ops/`.
- [x] `uv run mkdocs build --strict` and `git diff --check` passed.

## Amendments and Blockers

None. Nothing was written to any lake, release, Neon or `contracts/`. Nothing was pushed.

## Handoff Notes

- **Resume at:** EPA Increment 2 under the pilot contract.
- **Watch out for:** Increment 3 state normalization must handle missing clocks (4.5% of eligible plays), the 26 out-of-range clocks, clock increases within a period, down-zero source rows and overtime eligibility. It must also measure PPA missingness among eligible scrimmage plays. Pushes stay held until the December 13 final close is verified and the owner requests one.
