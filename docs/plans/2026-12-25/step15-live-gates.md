# Step 1.5 live gates: four approval packages

- **Status:** Implemented 2026-12-26. Each package was approved separately and completed; [sequence 9 certification](evidence/step15-0032/README.md#certification-at-sequence-9-step-15-closeout) closed Step 1.5. Prepared 2026-12-25; the text below is the procedure as prepared. **This document authorizes nothing.**
- **Built by:** the [offline contract](step15-migration-0032.md). Nothing here has run against a live database or R2.

## Before any package

1. `dev` pushed and CI green. The `0032` suites have run only on PostgreSQL 14; CI runs 16. The push is its own approval.
2. A clean, reviewed commit. Set `SHA=$(git rev-parse HEAD)`.
3. Each `$OUT`, `$APP` and `$PROJ` below is a new mode-0700 directory outside every worktree.
4. No weekly run active.

Order: A, then B, then C, then D. `0032` pins ledger sequence 8, so A and B must finish before D appends manifest 9. A later rerun of the apply command only re-verifies the schema.

## A. Preview migration `0032`

**Writes:** Preview schema only (drops the two unused `0031` views and three functions, creates the outcome objects, records `0032`). No data change.

Step 1, read-only probe (full ownership, grant, view and fingerprint check while still at `0031`):

```
mkdir -m 700 "$OUT/probe"
zsh scripts/ops/with_preview_env.sh zsh -c 'DATABASE_URL="$PREVIEW_DATABASE_URL" exec uv run --no-sync python scripts/ops/run_scoped.py --scope history-read -- python scripts/ops/history_certification.py --pin conf/history/certification_pin_seq8_v1.json --out-dir "$1" --reviewed-commit "$2" --source preview' sh "$OUT/probe" "$SHA"
```

Expected: exit 2, `refused: target is not at 0032`. Any other refusal stops the package. Preview's grants have never been checked this strictly, because its schema was provisioned by hand.

Step 2, apply with the migrator login. Step 3, run this same apply command a second time to re-verify the schema:

```
zsh scripts/ops/with_preview_env.sh uv run --no-sync python scripts/ops/run_scoped.py --scope history-read -- python scripts/pipeline/migrate_db.py --database-env DATABASE_URL --restricted 0032 --target preview
```

- **Expected:** `Applied migrations: 0032`, then `none`.
- **Guards:** pinned target; migrator role; projector lock; installed checksums; full `0031` state; head `b2b88fd9…1dac` at sequence 8 with 102,815 events; full `0032` state before commit.
- **Also record:** the server version (only 14 and 16 will have been exercised).
- **Abort:** any refusal. The transaction rolls back.
- **Rollback after commit:** a forward `0033` with views and functions only, under its own approval.

## B. Production migration `0032`

Only after A is verified. Same effect on Production.

```
zsh scripts/ops/with_production_owner_env.sh uv run --no-sync python scripts/ops/run_scoped.py --scope history-read -- python scripts/pipeline/migrate_db.py --database-env DATABASE_URL --restricted 0032 --target production --expected-active-release production-season-2026-85c47f754f2351405181a679
```

- **Expected:** `Applied migrations: 0032`; a rerun prints `none`. Serving tables, release and permissions unchanged.
- **Check first:** the active Production release still equals the pinned one. A different release means stop and re-review.
- **Abort and rollback:** as in A.

After A and B, certify at sequence 8. `--compare` is **required** on the database runs; acceptance is `compared_identical: true` on both.

```
uv run --no-sync python scripts/ops/run_scoped.py --scope archive-read -- uv run --no-sync python scripts/ops/history_certification.py --pin conf/history/certification_pin_seq8_v1.json --out-dir "$OUT/cert" --reviewed-commit "$SHA" --source r2
zsh scripts/ops/with_preview_env.sh zsh -c 'DATABASE_URL="$PREVIEW_DATABASE_URL" exec uv run --no-sync python scripts/ops/run_scoped.py --scope history-read -- python scripts/ops/history_certification.py --pin conf/history/certification_pin_seq8_v1.json --out-dir "$1" --reviewed-commit "$2" --source preview --compare "$1"/certification-r2.json' sh "$OUT/cert" "$SHA"
zsh scripts/ops/with_production_pipeline_env.sh uv run --no-sync python scripts/ops/run_scoped.py --scope history-read -- python scripts/ops/history_certification.py --pin conf/history/certification_pin_seq8_v1.json --out-dir "$OUT/cert" --reviewed-commit "$SHA" --source production --compare "$OUT/cert/certification-r2.json"
```

The offline run on a private ledger copy gave report `f0559f2a…449b` in 29 seconds ([evidence](evidence/step15-0032/certification-seq8-offline.json)); all three should match it.

## C. Identity reads and build (140 schedule events)

**Reads:** 10 Preview `catalog.dataset_versions` rows, the 39 ledger objects and one lake object (identity columns). **Writes:** nothing remote.

**Variables (names only):** `CFB_R2_ARCHIVE_READ_{ACCOUNT_ID,ACCESS_KEY,SECRET_KEY,BUCKET,ENDPOINT}`, `CFB_R2_LAKE_READ_{ACCOUNT_ID,ACCESS_KEY,SECRET_KEY}`, `CFB_R2_BUCKET`; the Preview wrapper supplies the database URL.

```
mkdir -m 700 "$OUT/refs"
zsh scripts/ops/with_preview_env.sh sh -c 'DATABASE_URL="$PREVIEW_DATABASE_URL" exec uv run python scripts/ops/run_scoped.py --scope history-read -- python scripts/ops/history_dry_run.py --stage preview-refs --out-dir "$1"' sh "$OUT/refs"
uv run python scripts/ops/run_scoped.py --scope archive-read -- python scripts/ops/history_identity.py --stage ledger --out-dir "$OUT/ledger-read" --reviewed-commit "$SHA"
uv run python scripts/ops/run_scoped.py --scope lake-read -- python scripts/ops/history_identity.py --stage build --out-dir "$OUT/build-1" --reviewed-commit "$SHA" --dataset-refs "$OUT/refs/dataset-refs.json"
uv run python scripts/ops/run_scoped.py --scope lake-read -- python scripts/ops/history_identity.py --stage build --out-dir "$OUT/build-2" --reviewed-commit "$SHA" --dataset-refs "$OUT/refs/dataset-refs.json"
uv run python scripts/ops/run_scoped.py --scope offline -- python scripts/ops/history_identity.py --stage plan --out-dir "$OUT/plan" --first "$OUT/build-1" --second "$OUT/build-2" --ledger-dir "$OUT/ledger-read/ledger"
```

- **Source pin:** 2025 `fbs_involved_games` version `af88b8bcc17f193c5dbbe872` (content `aade0e4a…99129bb5`). References are filtered to it before any read.
- **Expected:** 10 references; 39 objects and 74,802,195 bytes; two identical builds of 140 events (46 FBS-vs-FBS postseason, 94 FBS-vs-FCS regular) from 934 source games; plan with head sequence 9, 102,955 events, 1,717 schedule events, 3 new objects and `increment-candidate.json`.
- **Abort:** pinned version absent, duplicated or contradicted; digest or population mismatch; missing season type; the two builds differ; live ledger differs from sequence 8; dirty tree.
- **Deliverable for D's approval:** the reviewed candidate. Take object digests only from `increment-candidate.json`.

## D. Manifest 9 append and projection

**Writes:** 3 new objects to the locked R2 ledger, then manifest 9 (140 events) into Preview and Production `history`. **The append cannot be undone**; a partial append is resumed, never deleted.

First, fill `conf/history/increments/manifest-0009-schedule-identity.json` from the reviewed candidate, set `review` to `{"status": "reviewed", "reference": "<approval>"}`, and commit (`SHA2`). Then check, **before appending**, that the Production active release and serving metadata still equal the pinned values: a later release makes the projection refuse after the append has happened.

Set `N=manifest-0009-schedule-identity`, `L=$OUT/ledger-read/ledger`. Each step is `uv run python scripts/ops/run_scoped.py --scope <scope> -- python scripts/ops/history_outcomes_append.py --increment $N --out-dir $APP …`:

| # | Scope | Arguments | Expected |
|---|---|---|---|
| 1 | `offline` | `--stage check --plan-dir $OUT/plan --original $L` | `bundle/` with 3 objects |
| 2 | `archive-read` | `--stage snapshot --label before --reviewed-commit $SHA2` | snapshot |
| 3 | `archive-write` | `--stage append --reviewed-commit $SHA2 --bundle $APP/bundle --original $L` | created 3, 6 PUT requests |
| 4 | `archive-read` | `--stage snapshot --label after --reviewed-commit $SHA2` | snapshot |
| 5 | `archive-write` | repeat step 3 | created 0, 0 PUT requests |
| 6 | `archive-read` | `--stage snapshot --label rerun --reviewed-commit $SHA2` | snapshot |
| 7 | `offline` | `--stage compare-snapshots` | exactly 3 added, rerun identical |
| 8 | `archive-read` | `--stage readback --reviewed-commit $SHA2 --original $L` | head 9, 42 objects |
| 9 | `offline` | `--stage rebuild --ledger-dir $APP/ledger` | 102,955 events, repeat adds 0 |

Steps 3 and 5 also need `CFB_R2_ARCHIVE_WRITE_{ACCOUNT_ID,ACCESS_KEY,SECRET_KEY,BUCKET,ENDPOINT}`. After a lost or interrupted PUT, rerun step 3 with the same `$APP`.

Projection, Preview then Production:

```
uv run python scripts/ops/run_scoped.py --scope archive-read -- python scripts/ops/history_preview_outcomes.py --increment $N --stage download --out-dir $PROJ --reviewed-commit $SHA2
uv run python scripts/ops/run_scoped.py --scope offline -- python scripts/ops/history_preview_outcomes.py --increment $N --stage check --out-dir $PROJ
zsh scripts/ops/with_preview_env.sh sh -c 'DATABASE_URL="$PREVIEW_DATABASE_URL" exec uv run python scripts/ops/run_scoped.py --scope history-read -- python scripts/ops/history_preview_outcomes.py --increment "$1" --stage "$2" --out-dir "$3" --reviewed-commit "$4"' sh $N preflight $PROJ $SHA2
```

Repeat the last command with `load`, `verify` and `repeat`. For Production, run `--stage check` with `history_production_outcomes.py`, then:

```
zsh scripts/ops/with_production_pipeline_env.sh uv run python scripts/ops/run_scoped.py --scope history-read -- python scripts/ops/history_production_outcomes.py --increment $N --stage <preflight|load|verify|repeat> --out-dir $PROJ --reviewed-commit $SHA2
```

- **Expected:** 42 objects downloaded; preflight at sequence 8; load adds manifest 9 to 102,955 events; repeat adds 0; serving digest unchanged.
- **Abort:** wrong target or role, schema state, capacity gate, serving digest, active release or any stored-row mismatch. A failed load leaves a verified prefix and is rerun.
- **After:** commit a new pin file `conf/history/certification_pin_seq9_v1.json` from the verified values, then run the three certification commands above against it. That certification closes Step 1.5.

After manifest 9, the loader without `--increment` refuses the new head. That is expected.
