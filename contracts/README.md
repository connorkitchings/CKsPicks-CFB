# Contracts

Single source of truth for shared contracts between the Python pipeline and the Next.js web app.

## Files

| File | Purpose |
|---|---|
| `schema.sql` | Canonical database schema (Postgres) |
| `migrations/` | Sole append-only upgrade history for existing databases |
| `schema.ts` | Drizzle ORM types (must match `schema.sql`) |
| `teams.py` | Python `TEAM_LOGO_MAP` for team name normalization (no longer used for web logos, which are keyed by CFBD team id; see `web/README.md`) |
| `teams.ts` | TypeScript `TEAM_LOGO_MAP` (must match `teams.py`) |
| `validation.py` | Cross-validation script to ensure all copies stay in sync |

## Serving contract

| Migration | Table | Purpose |
|---|---|---|
| `0025_season_releases.sql` | `season_releases`, `season_release_policies`, `season_release_*` | Verified immutable serving projections and atomic stage/activate/rollback |
| `0019_game_venues.sql` | `game_venues` | Venue, city and state per game |
| `0020_team_season_stats.sql` | `team_season_stats` | Pre-game team stats and national ranks (long format) |
| `0016`/`0017` | `prediction_market_selections` | Best-quote selection per lean (source book) |

The active V5 season release is serving authority. Legacy `prediction_runs` and `current_week` remain for compatibility; the web fallback is used only when no season release is active. Weekly publication must use `run_season.py`, not direct writes to legacy tables. Pipeline, web and owner/migrator privileges are distinct; see the runbook for verified environment and role selection.

An `ADD COLUMN` to an existing `season_release_*` table must be nullable and registered in `POST_STAGING_NULLABLE_COLUMNS` in `src/cks_picks_cfb/season/release.py` in the same change. Retained releases hashed their rows without the column, so readback (and therefore rollback) accepts that hash only through the registry, and only while every registered value is NULL. Its test must cover rollback to a release staged before the column existed (see `test_rollback_to_release_staged_before_0029_succeeds`).

## Usage

### Validate sync

```bash
uv run python contracts/validation.py
```

Or via Makefile:

```bash
make contracts-check
```

### Apply migrations

> **Complex migration? Switch Gemini to Carbon High before planning or reviewing SQL.** Use Claude Opus for the equivalent review. Examples include multi-table backfills, trigger or privilege changes, long locks and changes that could break rollback to a retained release. Check the recovery plan and verify the target before execution. See [model choice and subagents](../.agent/CONTEXT.md#model-choice-and-subagents).

```bash
PYTHONPATH=src uv run python scripts/pipeline/migrate_db.py \
  --database-url "$REVIEWED_MIGRATOR_DATABASE_URL"
```

Set `REVIEWED_MIGRATOR_DATABASE_URL` to the verified URL for the intended branch.
For the repository's Preview branch, use the Keychain wrapper described in the
[weekly runbook](../docs/ops/weekly_runbook.md). `make migrate-db` is disabled
because `ENV=preview` never selected a database for that target.

An existing database applies each checksummed migration exactly once and rejects
edited migration history. A database that is only partly initialized (tables,
`schema_migrations` rows and the `history` schema disagreeing) is refused.

### Restricted migrations

`0032_history_outcomes.sql` is restricted: `db/migrations.py` pins its sha256
(`RESTRICTED`), and both the file and its copy in `schema.sql` must match on every
run. The ordinary command (and both history-only commands) commits the migrations
before it, then stops and reports it as held. It exits non-zero only when an
unrestricted migration is waiting behind it.

An empty database is bootstrapped from the reconstructed `schema.sql` snapshot only
inside a verified disposable bootstrap (`db/disposable.py`: a database the helper
created on a socket or loopback server and stamped with a token). Any other empty
target is refused before anything is written.

| Command (add to `scripts/pipeline/migrate_db.py`) | Effect |
|---|---|
| `--database-url <local server> --bootstrap-local NAME` | Creates database `NAME` on a local server and bootstraps it |
| `--database-url <local db> --restricted 0032 --target local` | Upgrades a local database already at `0031`; no ledger pins |
| `--database-env DATABASE_URL --restricted 0032 --target preview` | Reviewed apply to the pinned Preview target (isolated migrator environment, own approval) |
| `... --restricted 0032 --target production --expected-active-release <id>` | Same for Production |

A real apply is one transaction: role, projector lock, installed checksums, full
`0031` state, the reviewed ledger head and event count, apply, record, full `0032`
state. A rerun only re-verifies the schema. Rollback after commit is a forward
`0033` (views and functions only).

**Limitation:** a new or rebuilt Neon database cannot be bootstrapped by the
ordinary command. It needs a reviewed change that pins the new target.

### Import in Python scripts

```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "contracts"))
from teams import TEAM_LOGO_MAP
```

### Web app

The web app has local copies in `web/src/lib/` (required for TypeScript module resolution).
The validation script ensures these stay in sync with `contracts/`.

## Editing Rules

1. **Always edit files in `contracts/` first** -- they are canonical.
2. Run `make contracts-check` after any edit.
3. If the web app local copies (`web/src/lib/schema.ts`, `web/src/lib/teams.ts`) differ, copy from `contracts/` to sync them.
4. Never add migrations under `web/db/migrations/`; that directory is legacy-only.
