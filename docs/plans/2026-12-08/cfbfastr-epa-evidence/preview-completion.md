# EPA input audit: Preview completion

Repository `15c87ac97568281e795901334fb8424952b4917f` (tree clean: True). [JSON evidence](preview-completion.json) holds every count, rates by play type and the full comparison detail. Status: **complete**.

## Silver plays pins

| Season | Version | Rows | Content SHA-256 | Schema | Captures | Census URI, rows, SHA |
|---|---|---:|---|---|---:|---|
| 2015 | `3f9a66519bdf8432dec92ba2` | 160,180 | `051bb4147922894a…` | plays_v1 | 16 | yes, yes, yes |
| 2016 | `4f44169a36791a47ca2ee3f4` | 158,518 | `3868214ad644c8cf…` | plays_v1 | 16 | yes, yes, yes |
| 2017 | `cbbb83533432f8637ffc979a` | 158,574 | `a27d3bf18993cc43…` | plays_v1 | 16 | yes, yes, yes |
| 2018 | `4709987c41cc3ad53174ba76` | 160,512 | `5d3b41d470ae0c7f…` | plays_v1 | 16 | yes, yes, yes |
| 2019 | `c012fe1be4f53f03f0beef28` | 159,915 | `e976f402689ae72c…` | plays_v1 | 16 | yes, yes, yes |
| 2021 | `0a3314a3d48c77c0141077c5` | 158,498 | `3a3d34bd58138306…` | plays_v1 | 16 | yes, yes, yes |

## Corrections parent

| Dataset | Version | Rows | Content SHA-256 | Schema |
|---|---|---:|---|---|
| data_corrections | `856e1bac8626b395e922464f` | 65 | `1231e08087a1c916…` | data_corrections_v1 |

## Raw clock and state coverage (all rows, before any fill)

| Season | Plays | Null clock min / sec | Clock out of range | OT plays | Clock increases | Null down | Null distance | Null to goal | Null scores off / def |
|---|---:|---|---:|---:|---|---:|---:|---:|---|
| 2015 | 160,180 | 4.851% / 4.851% | 0 | 593 | 76 (0.051%) | 0.000% | 0.000% | 0.000% | 0.000% / 0.000% |
| 2016 | 158,518 | 4.757% / 4.757% | 0 | 576 | 98 (0.066%) | 0.000% | 0.000% | 0.000% | 0.000% / 0.000% |
| 2017 | 158,574 | 4.684% / 4.684% | 0 | 559 | 63 (0.043%) | 0.000% | 0.000% | 0.000% | 0.000% / 0.000% |
| 2018 | 160,512 | 4.341% / 4.341% | 0 | 471 | 74 (0.049%) | 0.000% | 0.000% | 0.000% | 0.000% / 0.000% |
| 2019 | 159,915 | 4.492% / 4.492% | 0 | 487 | 80 (0.054%) | 0.000% | 0.000% | 0.000% | 0.000% / 0.000% |
| 2021 | 158,498 | 4.331% / 4.331% | 78 | 244 | 677 (0.457%) | 0.000% | 0.000% | 0.000% | 0.000% / 0.000% |

Out-of-range counts overlap (minutes outside 0–15, seconds outside 0–59, total above 900). Clock increases are a diagnostic within game and period in play order.

## 2021 rebuild

| Comparison | Rows | Rows only left / right | Differing cells | Dtype differences | Equal |
|---|---|---|---|---|---|
| Rebuilt v1 vs pinned v1 | 150,827 / 150,827 | 0 / 0 | 0 | 0 | True |
| v1 vs v2 outside the collision game | 150,641 / 150,641 | 0 / 0 | 0 | 0 | True |

Cell equality is the reproduction gate. Byte equality through `lake.parquet_bytes`: False (reported only). The v2 build (150,828 rows) passed both v2 contracts and is stage `ratings-lab/v1/runs/epa-byplay-v2-2021-dee7d8891103/epa-byplay.json`.

## Collision resolution

Game 401310699, drive 5, play 6. V1 retains `-217` and drops `['-218']`. Census drop candidates: `['-218']`.

| Provider ID | Play type | Yards | PPA | Play text |
|---|---|---:|---:|---|
| `-217` | Pass Reception | 6 | 0.01700202086068624 | Jonah Johnson pass to O'Maury Samuels to NMSt14 for 6 yards |
| `-218` | Rush | 2 | -0.02931750568170164 | Juwaun Price rush to NMSt16 for 2 yards |

## Clock join on (season, game_id, provider ID)

| v2 rows | Plays rows | Matched | v2 unmatched | Plays unmatched | Duplicate keys v2 / plays | One to one |
|---:|---:|---:|---:|---:|---|---|
| 150,828 | 158,498 | 150,828 | 0 | 7,670 | 0 / 0 | True |

Eligible scrimmage plays: 110,979, clock missing on 5,009 (4.513%), out of range on 26, overtime 0.

## Stop gates

None.
