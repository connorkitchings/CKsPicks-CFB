# EPA input audit (partial)

The local 6A mirror covers all retained byplay_v1 rows, including special teams. The [JSON evidence](input-audit.json) gives rates by season and play type, timeout ranges, PPA missing reasons and source hashes. Rates use all rows in each group. Zero counts include genuine zeros. Range flags overlap and do not establish model eligibility.

## Input trace

Paths relative to src/cks_picks_cfb. E refers to features/byplay/enrichment.py and B to data/silver/builders.py. Silver plays and v2 columns are traced from code, pending source verification.

| Input | Silver plays | byplay_v1 | byplay_v2 | Processing |
|---|---|---|---|---|
| Clock | clock_minutes, clock_seconds | absent | absent | B293–297 flattens clock. E678–755 drops it. Join before deriving seconds left in the half. Validate 0–15:00. |
| Period | quarter or period | quarter | quarter | E310–311 aliases period. E348–350 fills 0. E427–429 defaults half to 3 outside periods 1–4. |
| Down | down | down | down | E332–345 fills 0. Use nullable source. |
| Distance | yards_to_first or distance | yards_to_first | yards_to_first | E308–309 aliases distance. E332–345 fills 0. E513–528 treats zero as goal distance for success only. |
| Field position | yards_to_goal, yard_line or yardline | yards_to_goal, yard_line | same as v1 | E312–313 aliases yardline. E332–345 fills both with 0. |
| Possession | offense, defense | offense, defense | same as v1 | E678–684 retains both. E430–432 defaults missing home column to offense for home_away only. |
| Pre-play score | offense_score, defense_score | offense_score, defense_score | same as v1 | E332–345 fills both with 0 before E426 subtracts. Verify score timing and possession changes before using as pre-play state. |
| Timeouts | offense_timeouts, defense_timeouts | offense_timeouts, defense_timeouts | same as v1 | E692–693 passes through without fill. Model requirement pending. |
| Identity | season, week, game_id, play_id | game_id, drive_number, play_number | season, game_id, source_play_id | B291–299 and B308–325 use canonical week, id alias and game lookup. E348–350 fills season, week and game_id with 0. E278–305 splits provider and sequence paths. data/play_identity.py:124 preserves string IDs. |
| Order | period, drive_number, play_number | quarter, drive_number, play_number | same plus order flags | E348–350 fills play_number and quarter with 0. E466–469 recalculates drives if any drive number is missing. E475–481 resolves drive IDs. E768–770 flags v2 after filtering. |
| Play type | play_type, yards_gained | play_type, yards_gained | same as v1 | E323–325 defaults to Uncategorized. E332–345 fills yards with 0. E434–464 sets unmatched flags to 0. E486–494 and E767 zero specific fumble yardage. E470–474 applies corrections. |
| PPA | ppa | ppa, ppa_missing_reason | same as v1 | E326–345 records missingness before numeric fill. Rebuild with nullable_ppa=True to bypass the legacy zero fill. |

## Local coverage

| Season | Plays | Null PPA | Down outside 1–4 | Distance ≤ 0 | Goal distance outside 1–99 | Missing period | Unresolved order | OT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 2015 | 153,165 | 28,820 (18.816%) | 1.161% | 3.189% | 1.197% | 0.000% | 0.000% | 0.349% |
| 2016 | 151,630 | 28,384 (18.719%) | 1.119% | 3.543% | 1.188% | 0.000% | 0.000% | 0.346% |
| 2017 | 151,523 | 28,698 (18.940%) | 1.136% | 3.916% | 1.245% | 0.000% | 0.000% | 0.335% |
| 2018 | 152,767 | 28,072 (18.376%) | 0.626% | 3.816% | 0.725% | 0.000% | 0.000% | 0.276% |
| 2019 | 151,921 | 28,009 (18.437%) | 0.586% | 3.820% | 0.696% | 0.000% | 0.000% | 0.284% |
| 2021 | 150,827 | 31,177 (20.671%) | 3.272% | 2.731% | 0.133% | 0.000% | 0.000% | 0.139% |

## Identity and open source checks

The [October census](../../2026-10-08/repair-track-evidence/play-identity-census.json) records game 401310699, drive 5, play 6 with provider IDs [-218, -217]. The v1 mirror lacks source_play_id and clock throughout. Its order flags cannot reveal discarded collisions. Rebuild v2 locally from verified 2021 Silver plays with build_preaggregation_pipeline(play_identity="byplay_v2", nullable_ppa=True). Check one-to-one clock matches on season, game_id and exact provider ID for retained plays. Compare v1 and v2 outside the collision and reconcile both IDs separately.

No Preview objects were read. The census lists candidates only. Verify source lineage, payload hashes, clock coverage and join cardinality before advancing.

| Season | Required for | 6A key | Unverified census candidate |
|---|---|---|---|
| 2015 | audit only | Not in the rebuild manifest. Locate in the Preview lake. | `lake/silver/dataset=plays/version=3f9a66519bdf8432dec92ba2/data.parquet` |
| 2016 | audit only | Not in the rebuild manifest. Locate in the Preview lake. | `lake/silver/dataset=plays/version=4f44169a36791a47ca2ee3f4/data.parquet` |
| 2017 | audit only | Not in the rebuild manifest. Locate in the Preview lake. | `lake/silver/dataset=plays/version=cbbb83533432f8637ffc979a/data.parquet` |
| 2018 | audit only | Not in the rebuild manifest. Locate in the Preview lake. | `lake/silver/dataset=plays/version=4709987c41cc3ad53174ba76/data.parquet` |
| 2019 | audit only | Not in the rebuild manifest. Locate in the Preview lake. | `lake/silver/dataset=plays/version=c012fe1be4f53f03f0beef28/data.parquet` |
| 2021 | audit, clock join and v2 rebuild | Not in the rebuild manifest. Locate in the Preview lake. | `lake/silver/dataset=plays/version=0a3314a3d48c77c0141077c5/data.parquet` |
