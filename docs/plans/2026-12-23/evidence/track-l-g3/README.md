# Step 1.5 Track L: G3 approval package

Status (2026-12-24): **G3 approved by the owner and executed; every step passed.** See [Results](#results). The package below is the text that was approved. [Track O and G4a](../../../2026-12-24/step15-track-o-g4a-request.md) are a separate decision.

## What G3 authorizes

1. Read-only Production preflight as `cks_prod_pipeline` and `neondb_owner`.
2. A fresh `archive-read` download of the ledger. No R2 writes.
3. Migration 0031 on Production through the guarded path.
4. The six-manifest history load as `cks_prod_pipeline`, a separate read-only verification and a repeat load that adds nothing.

It does not authorize outcome reads, R2 writes, Preview changes, a web deploy, pruning or a push.

## What is bound to the approval

| Item | Value |
|---|---|
| Migration | `0031_history_schema.sql`, SHA-256 `a1dfa68d9a5b01d2ab735b0eebb63652878cea96faf67b5465c819588dd0bcfe` |
| Ledger head | sequence 6, `7e4966543e25287c9f026724d2c36431dc1dac31de257284914a06ddcba29861` |
| Events | 91,567; ordered hash `ddc04c142db6404d8bef23957f33050c2b6229b9ccc4a21c1c74d1fd01940c9d` |
| Production target digest | `b44fa60c743e903c4df5570580aea69378b51425bd6b9be30523dece9b5bc218` |
| Active release (extra evidence only) | `production-season-2026-85c47f754f2351405181a679` |
| Expected changes | One `history` schema (2 tables, views, functions, triggers), one `schema_migrations` row, 6 manifests, 91,567 events |
| New roles or grants | None beyond what 0031 itself grants. No owner provisioning |
| Code | The commit that adds this package |

### Production target digest

The digest is pinned in `src/cks_picks_cfb/db/production_history.py`; no flag or environment variable overrides it. It was computed offline from the local `DATABASE_URL` in `.env` and `web/.env` (identical), not from the Keychain URLs the run connects with. The session log `session_logs/archive/daily/2026-09-29/13-v5-intended-update-production-packet.md` records that `.env` and the Keychain pipeline URL resolved to the same host. Local files are not the Neon console, so please confirm it (step 1 below).

## Capacity

| | Bytes |
|---|---:|
| Last observed Production size (2026-12-24 Preview evidence; refreshed at preflight) | 445,440,000 |
| Expected growth (measured on Preview) | 101,662,720 |
| Projected | about 547,100,000 |
| Required free before load (3 times the growth; our safety margin, not a Neon rule) | 304,988,160 |
| Headroom | **unknown offline** |

Neon's [plans page](https://neon.com/docs/introduction/plans) says paid plans have no hard per-branch size limit. It does not document `neon.max_cluster_size`. The preflight reads that setting and treats an absent or non-positive value as unknown, never as unlimited. In that case it stops unless a ceiling is given. Proposed ceiling: 2,147,483,648 bytes (2 GiB). This is an operating budget you set, not a Neon limit.

## Compatibility with what is deployed

Checked offline against local `origin/main` (`ccd361a7`) and `origin/dev` (`5fe43063`) as last fetched. No conflict found.

- The deployed migration runner applies only files in its own tree and ignores other recorded versions, so a run from `main` or `origin/dev` does not fail on a recorded 0031.
- No workflow runs migrations. The weekly automation uses the pipeline logins and no code on either ref reads `history`.
- The release and web code query only `public` and `ops` objects. 0031 creates a new schema and changes no existing object; its only lock on an existing table is on `schema_migrations`.
- No other migration numbered 0031 exists in any local ref.
- Limits: Production will record a migration whose file exists only on unpushed local `dev`. Run `git fetch` and repeat this check before executing. Which database login Vercel uses cannot be checked from here; if it is the owner login, it could read `history`, as it can any table.

## Readiness evidence

- Independent review: two must-fix findings (the schema check accepted several altered schemas; a session-level read-only setting could leak through Neon's pooler) and three should-fix findings. All were fixed and the reviewer verified the fixes.
- The history and migration tests pass on PostgreSQL 14 and on 18.7, the version Production reports.
- Not testable offline: Neon's role memberships and default privileges, the login stored in the Keychain owner item (it must be `neondb_owner`), whether the Keychain URLs carry `sslmode=require` or stricter, the `neon.max_cluster_size` value, and whether both roles may connect to every database on the branch (the capacity check sums all of them and treats a refusal as unknown, which no ceiling overrides). Each fails closed: the preflight stops, or the migration rolls back.

## Procedure after approval

Run from a clean checkout of the named commit. `<root>` is a new private scratch directory (`mktemp -d`). Each command is its own process. `REL` is the active release above. Both Keychain URLs must set `sslmode=require`, `verify-ca` or `verify-full`.

1. Confirm the target: in the Neon console, open branch `br-winter-forest-atfe6qal`, copy the direct host and database name, and run the line below. It must print the digest above.

   ```bash
   python3 -c 'import hashlib;h=input("direct host: ").strip().replace("-pooler.",".");d=input("database: ").strip();print(hashlib.sha256((h+"/"+d).encode()).hexdigest())'
   ```

2. Download, then check offline:

   ```bash
   uv run python scripts/ops/run_scoped.py --scope archive-read -- python scripts/ops/history_ledger.py --root <root> --download <root>/ledger
   uv run python scripts/ops/run_scoped.py --scope offline -- python scripts/ops/history_production.py --root <root> --check-ledger
   ```

3. Preflight both roles:

   ```bash
   zsh scripts/ops/with_production_pipeline_env.sh uv run python scripts/ops/run_scoped.py --scope history-read -- python scripts/ops/history_production.py --root <root> --preflight --role pipeline --expected-active-release REL --capacity-limit-bytes 2147483648
   zsh scripts/ops/with_production_owner_env.sh uv run python scripts/ops/run_scoped.py --scope history-read -- python scripts/ops/history_production.py --root <root> --preflight --role owner --expected-active-release REL --capacity-limit-bytes 2147483648
   ```

4. Migrate:

   ```bash
   zsh scripts/ops/with_production_owner_env.sh uv run python scripts/ops/run_scoped.py --scope history-read -- python scripts/pipeline/migrate_db.py --database-env DATABASE_URL --production-history-only --expected-active-release REL
   ```

5. Load, verify on a new connection, then repeat the load:

   ```bash
   zsh scripts/ops/with_production_pipeline_env.sh uv run python scripts/ops/run_scoped.py --scope history-read -- python scripts/ops/history_production.py --root <root> --load --capacity-limit-bytes 2147483648
   zsh scripts/ops/with_production_pipeline_env.sh uv run python scripts/ops/run_scoped.py --scope history-read -- python scripts/ops/history_production.py --root <root> --verify
   ```

6. Confirm `/api/health` reports the same release and record the database size.

### Failure and recovery

- **Failed migration:** the schema and ledger row roll back together. Confirm with the owner preflight before any retry.
- **Already applied:** rerunning step 4 re-verifies ownership, structure and privileges and prints `none`. A schema without a recorded 0031, or a failed check, is refused.
- **Stopped load:** a committed prefix remains. Rerunning step 5 reconciles it against the ledger and resumes only from a verified ancestor. Drift or a fork stops the run; nothing is repaired.
- There is no scripted removal of `history`. Its tables are append-only; dropping the schema would be a separate owner decision.

## Results

Run on 2026-12-24 from a clean checkout of `a46cd53c`, about 16:07 to 16:12 UTC. No code changed. No step was retried.

| Step | Result | Receipt |
|---|---|---|
| Compatibility | Remote `main` `ccd361a7` and `dev` `5fe43063` unchanged, one version of 0031 across refs, no run queued or in progress | |
| Ledger | 32 objects, head sequence 6, 91,567 events, approved hash | [download](ledger-download.txt), [check](ledger-check.txt) |
| Preflight | Both roles, no problems; only 0031 pending, no `history` schema | [pipeline](preflight-pipeline-before-migration.json), [owner](preflight-owner-before-migration.json) |
| Migration | `Applied migrations: 0031`; owner preflight afterwards verifies ownership, structure and privileges | [migrate](migrate.txt), [after](preflight-owner-after-migration.json) |
| Load | Six manifests, serving digest unchanged | [receipt](load-initial.json) |
| Verify (new connection) | Head, hash and counts match | [receipt](verify.json) |
| Repeat load | `loaded: []` | [receipt](load-repeat.json) |
| Health | Same release and run before and after | [before](health-before.json), [after](health-after.json) |

**Reconciliation** ([file](reconciliation.json)): the fresh R2 download (recounted offline), the committed Preview receipts and Production agree on head sequence 6 (`7e496654…9861`), 91,567 events and ordered hash `ddc04c14…0c9d`. Per-type counts match between R2 and Production: 53,719 attestations, 26,492 forecasts, 9,775 market snapshots, 1,577 scheduled games, 3 catalog snapshots, 1 activation snapshot.

**Coverage** (computed from the R2 ledger that Production matches, not queried on Production): 2025 has 762 FBS-vs-FBS and 32 FBS-vs-FCS scheduled games; 2026 has 775 FBS-vs-FBS regular-season games and 8 CFP identities.

**Storage:** the Production database grew from 445,440,000 to 547,102,720 bytes, the same 101,662,720 bytes as Preview; the `history` tables with indexes are 101,580,800 bytes. All databases on the branch total 570,589,184 bytes against the 2,147,483,648 byte ceiling.

**Capacity setting:** the limit applied was the owner ceiling. The receipts do not distinguish an unset `neon.max_cluster_size` from one above 2 GiB, and no extra query was run.

Track L is complete. Step 1.5 stays In Progress.

## Carried limitations

56 freeze attestations are `NOT_VERIFIED`. 2026 population coverage is incomplete. 8 CFP identities are unverified. 3 catalog records lack publication evidence. 9 releases are bundle-only exceptions. Preview-only evidence is `NOT_VERIFIED`. 2015 to 2024 quote ingestion is undecided. Step 1.5 stays In Progress.
