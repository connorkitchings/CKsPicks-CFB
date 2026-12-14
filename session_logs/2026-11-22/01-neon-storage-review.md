# Session: Neon storage review and Launch upgrade deferral

## TL;DR

- **Worked On:** Whether the Neon Free plan's 1 GB cap blocked the 2026-11-22 Week 12 to 13 close, and whether to upgrade to Launch.
- **Outcome:** The cap applies per branch (1024 MB), not per project. The close succeeded with no `DiskFull`. Owner decision: stay on Free and watch; upgrade to Launch if Production passes about 900 MB.
- **Next:** After each close, run the size check below. Upgrade (owner console action) if Production is over about 900 MB.

**tags:** ["ops", "neon", "cost"]

## Findings

- Neon org `Connor-Kitchings-Projects` and project `red-cloud-34959964` are on the Free plan, `branch_logical_size_limit` 1024 MB.
- On 2026-11-15 Preview alone at 1018 MB triggered `DiskFull ... project size limit (1024 MB)`. Every write since then succeeded with the combined size above 1 GB (Week 12 close, Monday 11-16 refresh, 11-18 rollback drill). The 2026-11-18 draft premise (cap per project) was wrong.
- Pre-close sizes (`pg_database_size`): Production 657.4 MB (10 releases), Preview 491.1 MB (6 releases).
- Week 13 close: workflow run `45046934299` succeeded, no `DiskFull` in its log. Post-close sizes: Production 750.0 MB, Preview 583.4 MB. Growth was about 92 MB per release on each branch, above the 70 MB first estimated.

## Decision

Stay on Free. Upgrade to Launch if Production passes about 900 MB. At about 90 MB per release Production reaches about 930 MB after the 2026-11-29 and 2026-12-13 closes, so expect to upgrade before or at the last close. Pruning and compaction stay frozen until after 2026-12-13.

## Size check (read-only)

```
zsh scripts/ops/with_production_pipeline_env.sh sh -c 'psql "$DATABASE_URL" -X -A -t -c "select round(pg_database_size(current_database())/1048576.0,1)"'
```

Use `with_preview_env.sh` for Preview.

## Launch cost forecast (fallback, $0.106 per CU-hour, $0.35 per GB-month, $0.20 per GB-month history, 10 branches included)

| Item | Basis | Per month |
|---|---|---|
| Compute | 9.8 CU-hours from Nov 1 to 18 (6.39 Production + 3.43 Preview), about 16 CU-hours a month | about $1.70 |
| Storage in season | about 1.3 GB now, rising about 0.18 GB per close | about $0.50 to $0.70 |
| Storage offseason | flat; lower if backlog package B4 prune tool runs | about $0.25 to $0.65 |
| Instant restore history | a 1-day window stays under 0.5 GB | under $0.10 |
| Extra branches | 2 of the 10 included | $0 |
| **Total** | | **about $2 to $3 a month, about $25 to $35 a year** |

The Free plan's "Increase your limits" add-on is a flat $10 a month, more than Launch at this usage.
